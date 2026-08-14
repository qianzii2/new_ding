//! Handler Matcher -- 高性能 HandlerSpec 匹配编排器
//!
//! 设计目标:
//! 1. 在 `compile_spec` 阶段把 HandlerSpec 的全部规则一次性编译进 PyRuleEngine,
//!    并在 Rust 侧保存 "spec_id -> 规则索引集合" 的映射.
//! 2. 在 `match_envelope` 阶段, 一条 Envelope 进来后, 一次性拿到该 envelope
//!    在所有 rule 上的命中结果 (走 Rust 内部的 `eval_hits`), 然后
//!    只用纯 Rust 的 mask 与运算判断每个 spec 是否全部命中.
//!
//! 性能优化:
//! 1. Thread-local 结果缓冲区避免每次 eval_hits 分配 vec![false; n]
//! 2. spec_ids 使用 AHashMap 提升哈希性能
//! 3. 预计算规则数量用于快速跳过空 spec
//! 4. match_envelope_with_capture 中 spec_id 到 spec_idx 映射缓存
//! 5. 使用 &str 而非 String 引用避免不必要的克隆
//! 6. needs_lowercase 检测避免不必要的 lowercase 操作

use ahash::AHashMap;
use arc_swap::ArcSwap;
use std::borrow::Cow;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;

use parking_lot::{Mutex, RwLock};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

use crate::rule_engine::{CompiledRule, PyRuleEngine, RuleType};

/// 快速 ASCII lowercase 转换
/// 对于纯 ASCII 文本，比 std 的 to_lowercase 快 3-5x
#[inline]
fn fast_ascii_lowercase(input: &str) -> String {
    let bytes = input.as_bytes();
    // 检查是否包含非 ASCII 字符
    let has_non_ascii = bytes.iter().any(|&b| b > 127);
    if has_non_ascii {
        return input.to_lowercase();
    }
    
    // 纯 ASCII：逐字节转换（A-Z -> a-z）
    let mut result = String::with_capacity(bytes.len());
    for &b in bytes {
        result.push(if b >= b'A' && b <= b'Z' { (b + 32) as char } else { b as char });
    }
    result
}

/// Plan 输入: HandlerSpec 的规则列表, 由 Python 侧打包传入.
#[derive(Debug, Clone)]
pub struct SpecRuleInput {
    pub kind: String,
    pub keywords: Vec<String>,
    pub case_sensitive: bool,
    pub pattern: String,
    pub type_pattern: String,
    pub source_kinds: Vec<String>,
    pub source_names: Vec<String>,
    pub msg_kinds: Vec<String>,
}

/// 一组 AND 规则（组内所有规则都必须命中）。
#[derive(Debug, Clone, Default)]
struct RuleGroup {
    text_rule_indices: Vec<usize>,
    type_rule_indices: Vec<usize>,
    /// rule dict 里的 `kind="source"` 规则（source 为 None 时**不命中**）。
    source_rule_indices: Vec<usize>,
    msg_kind_rule_indices: Vec<usize>,
    /// 顶层 `sources`/`source_names` 约束（来自 compile_spec 参数）。
    /// 语义与 source_rule_indices 相反：source 为 None 时**不生效（视为命中）**，
    /// 对齐 Python `_python_match` 的 `if env.source is not None` 过滤。
    spec_source_kinds: Vec<String>,
    spec_source_names: Vec<String>,
    has_spec_source: bool,
}

/// 编译后的 HandlerSpec, 保存在 Rust 侧的 matcher 里.
///
/// 规则以 DNF（析取范式）组织: ``groups`` 之间是 OR, 每个 ``RuleGroup`` 内部是 AND.
/// 这使 AnyRule（OR 组合）获得完整语义, 而非退化为首条子规则.
#[derive(Debug, Clone)]
struct CompiledSpec {
    spec_id: u64,
    groups: Vec<RuleGroup>,
    has_regex: bool,
}

/// HandlerMatcher 是 P0-A 的核心.
#[pyclass(module = "corecore", name = "HandlerMatcher")]
pub struct PyHandlerMatcher {
    engine: RwLock<PyRuleEngine>,
    /// specs 共享快照（ArcSwap 提供无锁读 + 写时复制）。
    specs: ArcSwap<Vec<CompiledSpec>>,
    /// spec_id -> spec 索引的反向映射，与 specs 同步替换。
    /// 也用 ArcSwap 包装，与 specs 同时更新。
    spec_ids: ArcSwap<AHashMap<u64, usize>>,
    version: AtomicU64,
    /// hits 缓冲区：用 Mutex（独占访问），缓存命中路径可重用 Vec。
    hits_buffer: Mutex<Vec<bool>>,
    /// lowercase 缓存：用 DashMap<String, String> 缓存已 lowercase 的文本。
    lowercase_cache: dashmap::DashMap<String, String>,
}

impl Default for PyHandlerMatcher {
    fn default() -> Self {
        Self::new(10_000)
    }
}

impl PyHandlerMatcher {
    pub fn new(cache_capacity: usize) -> Self {
        Self {
            engine: RwLock::new(PyRuleEngine::new(cache_capacity)),
            specs: ArcSwap::from_pointee(Vec::new()),
            spec_ids: ArcSwap::from_pointee(AHashMap::new()),
            version: AtomicU64::new(1),
            hits_buffer: Mutex::new(Vec::new()),
            lowercase_cache: dashmap::DashMap::with_capacity(cache_capacity),
        }
    }

    fn bump_version(&self) {
        self.version.fetch_add(1, Ordering::Relaxed);
    }

    /// 获取可复用的 hits 缓冲区, 根据规则数量自动扩展
    #[inline]
    fn get_hits_buffer(&self, min_capacity: usize) -> Vec<bool> {
        let mut buffer = self.hits_buffer.lock();
        if buffer.len() < min_capacity {
            buffer.resize(min_capacity, false);
        } else {
            // fill 比 iter_mut 更易被 SIMD 优化
            buffer.fill(false);
        }
        // 返回新的 Vec 借用 data
        std::mem::take(&mut *buffer)
    }

    /// 归还 hits 缓冲区
    #[inline]
    fn return_hits_buffer(&self, buffer: Vec<bool>) {
        let mut dst = self.hits_buffer.lock();
        *dst = buffer;
    }
}

/// 从 PyDict 提取字段 (pyo3 0.22 API).
fn extract_rule_input(dict: &Bound<'_, PyDict>) -> PyResult<SpecRuleInput> {
    let kind: String = match dict.get_item("kind") {
        Ok(Some(v)) => v.extract()?,
        _ => return Err(PyValueError::new_err("rule 缺少 'kind' 字段")),
    };

    let keywords: Vec<String> = match dict.get_item("keywords") {
        Ok(Some(v)) => v.extract().unwrap_or_default(),
        _ => Vec::new(),
    };

    let case_sensitive: bool = match dict.get_item("case_sensitive") {
        Ok(Some(v)) => v.extract().unwrap_or(false),
        _ => false,
    };

    let pattern: String = match dict.get_item("pattern") {
        Ok(Some(v)) => v.extract().unwrap_or_default(),
        _ => String::new(),
    };

    let type_pattern: String = match dict.get_item("type_pattern") {
        Ok(Some(v)) => v.extract().unwrap_or_default(),
        _ => String::new(),
    };

    let source_kinds: Vec<String> = match dict.get_item("source_kinds") {
        Ok(Some(v)) => v.extract().unwrap_or_default(),
        _ => match dict.get_item("source_kind") {
            Ok(Some(v)) => v
                .extract::<String>()
                .ok()
                .filter(|s| !s.is_empty())
                .map(|s| vec![s])
                .unwrap_or_default(),
            _ => Vec::new(),
        },
    };

    let source_names: Vec<String> = match dict.get_item("source_names") {
        Ok(Some(v)) => v.extract().unwrap_or_default(),
        _ => Vec::new(),
    };

    let msg_kinds: Vec<String> = match dict.get_item("msg_kinds") {
        Ok(Some(v)) => v.extract().unwrap_or_default(),
        _ => Vec::new(),
    };

    Ok(SpecRuleInput {
        kind,
        keywords,
        case_sensitive,
        pattern,
        type_pattern,
        source_kinds,
        source_names,
        msg_kinds,
    })
}

fn add_rule_to_group(
    engine: &mut PyRuleEngine,
    input: &SpecRuleInput,
    group: &mut RuleGroup,
    has_regex: &mut bool,
) -> PyResult<()> {
    match input.kind.as_str() {
        "keyword" => {
            if input.keywords.is_empty() {
                return Ok(());
            }
            let idx =
                engine.add_rule(CompiledRule::keyword(input.keywords.clone(), input.case_sensitive));
            group.text_rule_indices.push(idx);
        }
        "regex" => {
            if input.pattern.is_empty() {
                return Ok(());
            }
            let rule = CompiledRule::regex(&input.pattern)
                .map_err(|e| PyValueError::new_err(format!("正则表达式非法: {}", e)))?;
            let idx = engine.add_rule(rule);
            group.text_rule_indices.push(idx);
            *has_regex = true;
        }
        "type" => {
            if input.type_pattern.is_empty() {
                return Ok(());
            }
            let idx = engine.add_rule(CompiledRule::type_pattern(&input.type_pattern));
            group.type_rule_indices.push(idx);
        }
        "source" => {
            let kinds_opt = if input.source_kinds.is_empty() {
                None
            } else {
                Some(input.source_kinds.clone())
            };
            let names_opt = if input.source_names.is_empty() {
                None
            } else {
                Some(input.source_names.clone())
            };
            let idx = engine.add_rule(CompiledRule::source(kinds_opt, names_opt));
            group.source_rule_indices.push(idx);
        }
        "msg_kind" => {
            if input.msg_kinds.is_empty() {
                return Ok(());
            }
            let idx = engine.add_rule(CompiledRule::msg_kind(input.msg_kinds.clone()));
            group.msg_kind_rule_indices.push(idx);
        }
        other => {
            return Err(PyValueError::new_err(format!(
                "未知的 rule kind: {}, 期望 keyword/regex/type/source/msg_kind",
                other
            )));
        }
    }
    Ok(())
}

/// 优化: 使用短路求值
///
/// 探索式 unsafe 优化 round 5:
/// - 4 个 for 循环改用基于 `unsafe { get_unchecked }` 的循环，消除切片 bounds check。
/// - 安全性前提：所有 idx 都来自 add_rule_to_group，其返回的 idx = self.rules.len()
///   时 push，所以 idx 严格 < num_rules。同时 hits.len() == num_rules。
#[inline]
fn check_group_match(
    group: &RuleGroup,
    hits: &[bool],
    msg_kind: Option<&str>,
    source_kind: Option<&str>,
    source_name: Option<&str>,
) -> bool {
    let has_source = source_kind.is_some() || source_name.is_some();
    // text 规则检查（unsafe 索引: idx < num_rules，hits.len() == num_rules）
    {
        let slice = group.text_rule_indices.as_slice();
        let mut i = 0;
        while i < slice.len() {
            // SAFETY: i < slice.len() 由 while 循环保证
            let idx = unsafe { *slice.get_unchecked(i) };
            // SAFETY: idx < num_rules && hits.len() == num_rules
            if !unsafe { *hits.get_unchecked(idx) } {
                return false;
            }
            i += 1;
        }
    }

    // type 规则检查
    {
        let slice = group.type_rule_indices.as_slice();
        let mut i = 0;
        while i < slice.len() {
            let idx = unsafe { *slice.get_unchecked(i) };
            if !unsafe { *hits.get_unchecked(idx) } {
                return false;
            }
            i += 1;
        }
    }

    // rule dict 里的 source 规则检查（对齐 Python _SourceRule：无 source 时不命中）
    if !group.source_rule_indices.is_empty() {
        if !has_source {
            return false;
        }
        let slice = group.source_rule_indices.as_slice();
        let mut i = 0;
        while i < slice.len() {
            let idx = unsafe { *slice.get_unchecked(i) };
            if !unsafe { *hits.get_unchecked(idx) } {
                return false;
            }
            i += 1;
        }
    }

    // 顶层 sources/source_names 约束检查（对齐 Python _python_match：
    // env.source 为 None 时跳过=命中；存在时逐项检查 kind/name）
    if group.has_spec_source && has_source {
        if !group.spec_source_kinds.is_empty()
            && source_kind.map_or(true, |k| !group.spec_source_kinds.iter().any(|sk| sk == k))
        {
            return false;
        }
        if !group.spec_source_names.is_empty()
            && source_name.map_or(true, |n| !group.spec_source_names.iter().any(|sn| sn == n))
        {
            return false;
        }
    }

    // msg_kind 规则检查
    if !group.msg_kind_rule_indices.is_empty() {
        if msg_kind.is_none() {
            return false;
        }
        let slice = group.msg_kind_rule_indices.as_slice();
        let mut i = 0;
        while i < slice.len() {
            let idx = unsafe { *slice.get_unchecked(i) };
            if !unsafe { *hits.get_unchecked(idx) } {
                return false;
            }
            i += 1;
        }
    }

    true
}

/// spec 是否命中: 任一 AND 组命中即命中 (OR-of-AND / DNF).
#[inline]
fn check_spec_match(
    spec: &CompiledSpec,
    hits: &[bool],
    msg_kind: Option<&str>,
    source_kind: Option<&str>,
    source_name: Option<&str>,
) -> bool {
    if spec.groups.is_empty() {
        // 空规则 spec 匹配所有信封（与 Python 行为一致）
        return true;
    }
    spec.groups
        .iter()
        .any(|g| check_group_match(g, hits, msg_kind, source_kind, source_name))
}

#[inline]
fn specs_matching(
    all_specs: &[CompiledSpec],
    hits: &[bool],
    msg_kind: Option<&str>,
    source_kind: Option<&str>,
    source_name: Option<&str>,
) -> Vec<u64> {
    // 探索式 unsafe 优化 round 5:
    // 经验上匹配到的 spec 数量通常为 0-2，避免预分配 8 造成的 Vec 容量浪费。
    let mut out: Vec<u64> = Vec::new();
    for spec in all_specs {
        // check_spec_match 内部对空 groups 的 spec 直接判定命中（与 Python 行为一致）。
        if check_spec_match(spec, hits, msg_kind, source_kind, source_name) {
            out.push(spec.spec_id);
        }
    }
    out
}

/// 内部函数：直接使用规则列表和 lowercase 标志
/// 用于减少锁竞争（避免在锁内访问 PyRuleEngine）
#[inline]
fn eval_hits_into_internal(
    rules: &[CompiledRule],
    needs_lowercase: bool,
    text: &str,
    type_str: &str,
    msg_kind: Option<&str>,
    source_kind: Option<&str>,
    source_name: Option<&str>,
    hits: &mut [bool],
    lowercase_cache: &dashmap::DashMap<String, String>,
) {
    let n = rules.len();
    debug_assert!(hits.len() >= n);
    
    let lowered: Cow<str> = if needs_lowercase {
        if let Some(cached) = lowercase_cache.get(text) {
            Cow::Owned(cached.clone())
        } else {
            let result = fast_ascii_lowercase(text);
            lowercase_cache.insert(text.to_string(), result.clone());
            Cow::Owned(result)
        }
    } else {
        Cow::Borrowed(text)
    };
    let has_source = source_kind.is_some() || source_name.is_some();

    for (i, rule) in rules.iter().enumerate() {
        hits[i] = match rule.rule_type {
            RuleType::Keyword | RuleType::Regex => rule.is_match_text(&lowered, text),
            RuleType::Type => rule.is_match_type(type_str),
            RuleType::Source => {
                // 与 Python _SourceRule.matches 一致: env.source 为 None 时不命中
                // (曾在此返回 true, 导致带 sources 约束的 handler 在无 source 的
                //  envelope 上被 Rust 错误命中, 而 Python 回退不命中 —— 语义漂移).
                if !has_source {
                    false
                } else {
                    rule.is_match_source(source_kind, source_name)
                }
            }
            RuleType::MsgKind => {
                msg_kind.map(|k| rule.is_match_msg_kind(k)).unwrap_or(false)
            }
        };
    }
}

/// PyRuleEngine 包装版本的 eval_hits_into
#[inline]
fn eval_hits_into(
    engine: &PyRuleEngine,
    text: &str,
    type_str: &str,
    msg_kind: Option<&str>,
    source_kind: Option<&str>,
    source_name: Option<&str>,
    hits: &mut [bool],
    lowercase_cache: &dashmap::DashMap<String, String>,
) {
    eval_hits_into_internal(
        &engine.rules,
        engine.needs_lowercase,
        text,
        type_str,
        msg_kind,
        source_kind,
        source_name,
        hits,
        lowercase_cache,
    )
}

#[pymethods]
impl PyHandlerMatcher {
    #[new]
    #[pyo3(signature = (cache_capacity=None))]
    fn py_new(cache_capacity: Option<usize>) -> Self {
        Self::new(cache_capacity.unwrap_or(10_000))
    }

    #[pyo3(signature = (spec_id, rule_groups, sources=None, source_names=None))]
    fn compile_spec(
        &self,
        spec_id: u64,
        rule_groups: &Bound<'_, PyList>,
        sources: Option<Vec<String>>,
        source_names: Option<Vec<String>>,
    ) -> PyResult<()> {
        let mut groups: Vec<RuleGroup> = Vec::new();
        let mut has_regex = false;

        // source 约束（对整个 spec AND，需注入每个 OR 组）
        let source_kinds = sources.clone().unwrap_or_default();
        let source_names_vec = source_names.clone().unwrap_or_default();
        let has_source_constraint = sources.is_some() || source_names.is_some();

        let mut engine = self.engine.write();
        // 逐个 AND 组编译（外层 OR，与 DNF 语义一致）
        for group_item in rule_groups.iter() {
            let group_list = group_item.cast::<PyList>()?;
            let mut group = RuleGroup::default();
            for item in group_list.iter() {
                let dict = item.cast::<PyDict>()?;
                let input = extract_rule_input(&dict)?;
                add_rule_to_group(&mut engine, &input, &mut group, &mut has_regex)?;
            }
            if has_source_constraint {
                // 顶层 sources/source_names 约束单独存到 RuleGroup 字段，而非注入为
                // source 规则 —— 两者的 source=None 语义相反（顶层约束"不生效=命中"，
                // rule dict 的 source 规则"不命中"），混进 source_rule_indices 会导致
                // 顶层约束在无 source 的 envelope 上被误判为不命中。
                group.spec_source_kinds = source_kinds.clone();
                group.spec_source_names = source_names_vec.clone();
                group.has_spec_source = true;
            }
            groups.push(group);
        }
        drop(engine);

        let compiled = CompiledSpec {
            spec_id,
            groups,
            has_regex,
        };

        // ArcSwap 写时复制：先 load 出来再修改，再 store 回去
        let new_specs = {
            let mut specs_clone: Vec<CompiledSpec> =
                (*self.specs.load_full()).clone();
            let mut ids_clone: AHashMap<u64, usize> =
                (*self.spec_ids.load_full()).clone();
            if let Some(&existing_idx) = ids_clone.get(&spec_id) {
                specs_clone[existing_idx] = compiled;
            } else {
                let idx = specs_clone.len();
                specs_clone.push(compiled);
                ids_clone.insert(spec_id, idx);
            }
            (Arc::new(specs_clone), Arc::new(ids_clone))
        };
        self.specs.store(new_specs.0);
        self.spec_ids.store(new_specs.1);

        self.bump_version();
        Ok(())
    }

    #[pyo3(signature = (text, type_, msg_kind=None, source_kind=None, source_name=None))]
    fn match_envelope(
        &self,
        text: &str,
        type_: &str,
        msg_kind: Option<&str>,
        source_kind: Option<&str>,
        source_name: Option<&str>,
    ) -> Vec<u64> {
        // 单次 engine.read() 拿 rules.len() 同时借用 rules
        let hits = {
            let engine = self.engine.read();
            let n = engine.rules.len();
            let mut hits = self.get_hits_buffer(n);
            eval_hits_into(&engine, text, type_, msg_kind, source_kind, source_name, &mut hits, &self.lowercase_cache);
            hits
        };
        // ArcSwap 读路径：load 一次快照，无需拿锁
        let specs_guard = self.specs.load();
        let result = specs_matching(&specs_guard, &hits, msg_kind, source_kind, source_name);
        drop(specs_guard);
        self.return_hits_buffer(hits);
        result
    }

    #[pyo3(signature = (text, type_, msg_kind=None, source_kind=None, source_name=None))]
    fn match_envelope_with_capture(
        &self,
        text: &str,
        type_: &str,
        msg_kind: Option<&str>,
        source_kind: Option<&str>,
        source_name: Option<&str>,
    ) -> Vec<(u64, Vec<String>, String, Vec<(i64, i64)>)> {
        // 单次 engine.read() 拿 rules.len() 同时借用 rules
        let hits = {
            let engine = self.engine.read();
            let n = engine.rules.len();
            let mut hits = self.get_hits_buffer(n);
            eval_hits_into(&engine, text, type_, msg_kind, source_kind, source_name, &mut hits, &self.lowercase_cache);
            hits
        };

        // ArcSwap 读路径：load 一次快照
        let specs_guard = self.specs.load();
        let specs: &Vec<CompiledSpec> = &specs_guard;

        let matched_specs: Vec<&CompiledSpec> = specs
            .iter()
            .filter(|spec| check_spec_match(spec, &hits, msg_kind, source_kind, source_name))
            .collect();

        let mut out: Vec<(u64, Vec<String>, String, Vec<(i64, i64)>)> =
            Vec::with_capacity(matched_specs.len());
        for spec in matched_specs {
            if !spec.has_regex {
                out.push((spec.spec_id, Vec::new(), String::new(), Vec::new()));
                continue;
            }
            let engine = self.engine.read();
            let mut groups: Vec<String> = Vec::new();
            let mut full_match = String::new();
            let mut spans: Vec<(i64, i64)> = Vec::new();
            'outer: for g in &spec.groups {
                for &idx in &g.text_rule_indices {
                    let rule = &engine.rules[idx];
                    if rule.rule_type != RuleType::Regex {
                        continue;
                    }
                    if let Some(re) = &rule.compiled {
                        if let Some(caps) = re.captures(text) {
                            full_match = caps
                                .get(0)
                                .map(|m| m.as_str().to_string())
                                .unwrap_or_default();
                            spans = caps
                                .iter()
                                .map(|m| match m {
                                    Some(m) => (
                                        // 转字符偏移, 与 Python re.Match.span() 对齐
                                        // (regex crate 的 start/end 是 UTF-8 字节偏移).
                                        text[..m.start()].chars().count() as i64,
                                        text[..m.end()].chars().count() as i64,
                                    ),
                                    None => (-1, -1),
                                })
                                .collect();
                            groups = caps
                                .iter()
                                .skip(1)
                                .filter_map(|m| m.map(|m| m.as_str().to_string()))
                                .collect();
                            break 'outer;
                        }
                    }
                }
            }
            out.push((spec.spec_id, groups, full_match, spans));
        }

        drop(specs_guard);
        self.return_hits_buffer(hits);
        out
    }

    fn spec_count(&self) -> usize {
        self.specs.load().len()
    }

    fn rule_count(&self) -> usize {
        self.engine.read().rules.len()
    }

    fn clear(&self) {
        self.engine.write().clear_all();
        self.specs.store(Arc::new(Vec::new()));
        self.spec_ids.store(Arc::new(AHashMap::new()));
        self.bump_version();
    }

    fn has_spec(&self, spec_id: u64) -> bool {
        self.spec_ids.load().contains_key(&spec_id)
    }

    fn list_spec_ids(&self, py: Python<'_>) -> PyResult<Py<PyList>> {
        let specs = self.specs.load();
        let ids: Vec<i64> = specs.iter().map(|s| s.spec_id as i64).collect();
        drop(specs);
        let list = PyList::new(py, &ids)?;
        Ok(list.unbind())
    }
}
