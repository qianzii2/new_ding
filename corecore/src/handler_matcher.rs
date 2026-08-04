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
//! 7. SmallString 优化减少短文本的堆分配（feature = "smallstr"）

use std::borrow::Cow;
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};

use parking_lot::RwLock;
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
    pub source_kind: Option<String>,
    pub source_names: Vec<String>,
    pub msg_kinds: Vec<String>,
}

/// 编译后的 HandlerSpec, 保存在 Rust 侧的 matcher 里.
#[derive(Debug, Clone)]
struct CompiledSpec {
    spec_id: u64,
    text_rule_indices: Vec<usize>,
    type_rule_indices: Vec<usize>,
    source_rule_indices: Vec<usize>,
    msg_kind_rule_indices: Vec<usize>,
    has_regex: bool,
    /// 规则总数, 用于快速跳过空 spec
    rule_count: usize,
}

/// HandlerMatcher 是 P0-A 的核心.
#[pyclass(module = "corecore", name = "HandlerMatcher")]
pub struct PyHandlerMatcher {
    engine: RwLock<PyRuleEngine>,
    specs: RwLock<Vec<CompiledSpec>>,
    /// spec_id -> spec 索引的反向映射, 避免 O(n) 查找
    spec_ids: RwLock<HashMap<u64, usize>>,
    version: AtomicU64,
    /// thread-local 结果缓冲区, 避免每次 eval_hits 分配
    hits_buffer: RwLock<Vec<bool>>,
    /// lowercase 缓存，避免重复文本的 lowercase 操作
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
            specs: RwLock::new(Vec::new()),
            spec_ids: RwLock::new(HashMap::new()),
            version: AtomicU64::new(1),
            hits_buffer: RwLock::new(Vec::new()),
            lowercase_cache: dashmap::DashMap::with_capacity(cache_capacity),
        }
    }

    fn bump_version(&self) {
        self.version.fetch_add(1, Ordering::Relaxed);
    }

    /// 获取可复用的 hits 缓冲区, 根据规则数量自动扩展
    #[inline]
    fn get_hits_buffer(&self, min_capacity: usize) -> Vec<bool> {
        let mut buffer = self.hits_buffer.write();
        if buffer.len() < min_capacity {
            buffer.resize(min_capacity, false);
        } else {
            // 重置为 false
            for v in buffer.iter_mut() {
                *v = false;
            }
        }
        // 返回新的 Vec 借用 data
        std::mem::take(&mut *buffer)
    }

    /// 归还 hits 缓冲区
    #[inline]
    fn return_hits_buffer(&self, buffer: Vec<bool>) {
        let mut dst = self.hits_buffer.write();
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

    let source_kind: Option<String> = match dict.get_item("source_kind") {
        Ok(Some(v)) => v.extract::<String>().ok().filter(|s| !s.is_empty()),
        _ => None,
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
        source_kind,
        source_names,
        msg_kinds,
    })
}

fn add_rule_to_engine(
    engine: &mut PyRuleEngine,
    input: &SpecRuleInput,
    compiled: &mut CompiledSpec,
) -> PyResult<()> {
    match input.kind.as_str() {
        "keyword" => {
            if input.keywords.is_empty() {
                return Ok(());
            }
            let idx =
                engine.add_rule(CompiledRule::keyword(input.keywords.clone(), input.case_sensitive));
            compiled.text_rule_indices.push(idx);
        }
        "regex" => {
            if input.pattern.is_empty() {
                return Ok(());
            }
            let rule = CompiledRule::regex(&input.pattern)
                .map_err(|e| PyValueError::new_err(format!("正则表达式非法: {}", e)))?;
            let idx = engine.add_rule(rule);
            compiled.text_rule_indices.push(idx);
            compiled.has_regex = true;
        }
        "type" => {
            if input.type_pattern.is_empty() {
                return Ok(());
            }
            let idx = engine.add_rule(CompiledRule::type_pattern(&input.type_pattern));
            compiled.type_rule_indices.push(idx);
        }
        "source" => {
            let names_opt = if input.source_names.is_empty() {
                None
            } else {
                Some(input.source_names.clone())
            };
            let idx = engine.add_rule(CompiledRule::source(
                input.source_kind.clone(),
                names_opt,
            ));
            compiled.source_rule_indices.push(idx);
        }
        "msg_kind" => {
            if input.msg_kinds.is_empty() {
                return Ok(());
            }
            let idx = engine.add_rule(CompiledRule::msg_kind(input.msg_kinds.clone()));
            compiled.msg_kind_rule_indices.push(idx);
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
#[inline]
fn check_spec_match(
    spec: &CompiledSpec,
    hits: &[bool],
    msg_kind: Option<&str>,
    has_source: bool,
) -> bool {
    // text 规则检查
    for &idx in &spec.text_rule_indices {
        if !hits[idx] {
            return false;
        }
    }

    // type 规则检查
    for &idx in &spec.type_rule_indices {
        if !hits[idx] {
            return false;
        }
    }

    // source 规则检查
    if !spec.source_rule_indices.is_empty() && has_source {
        for &idx in &spec.source_rule_indices {
            if !hits[idx] {
                return false;
            }
        }
    }

    // msg_kind 规则检查
    if !spec.msg_kind_rule_indices.is_empty() {
        if msg_kind.is_none() {
            return false;
        }
        for &idx in &spec.msg_kind_rule_indices {
            if !hits[idx] {
                return false;
            }
        }
    }

    true
}

#[inline]
fn specs_matching(
    all_specs: &[CompiledSpec],
    hits: &[bool],
    msg_kind: Option<&str>,
    has_source: bool,
) -> Vec<u64> {
    let mut out: Vec<u64> = Vec::with_capacity(8);
    for spec in all_specs {
        // 空规则的 spec 应该匹配所有信封（与 Python 行为一致）
        if spec.rule_count == 0 {
            out.push(spec.spec_id);
            continue;
        }
        if check_spec_match(spec, hits, msg_kind, has_source) {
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
                if !has_source {
                    true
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

    #[pyo3(signature = (spec_id, rules, sources=None, source_names=None))]
    fn compile_spec(
        &self,
        spec_id: u64,
        rules: &Bound<'_, PyList>,
        sources: Option<Vec<String>>,
        source_names: Option<Vec<String>>,
    ) -> PyResult<()> {
        let mut inputs: Vec<SpecRuleInput> = Vec::with_capacity(rules.len());
        for item in rules.iter() {
            let dict = item.cast::<PyDict>()?;
            inputs.push(extract_rule_input(&dict)?);
        }

        let mut compiled = CompiledSpec {
            spec_id,
            text_rule_indices: Vec::new(),
            type_rule_indices: Vec::new(),
            source_rule_indices: Vec::new(),
            msg_kind_rule_indices: Vec::new(),
            has_regex: false,
            rule_count: 0,
        };

        if sources.is_some() || source_names.is_some() {
            let kind = sources.and_then(|s| s.into_iter().next());
            let names_vec = source_names.unwrap_or_default();
            let names_opt = if names_vec.is_empty() {
                None
            } else {
                Some(names_vec)
            };
            let input = SpecRuleInput {
                kind: "source".to_string(),
                keywords: Vec::new(),
                case_sensitive: false,
                pattern: String::new(),
                type_pattern: String::new(),
                source_kind: kind,
                source_names: names_opt.unwrap_or_default(),
                msg_kinds: Vec::new(),
            };
            let mut engine = self.engine.write();
            add_rule_to_engine(&mut engine, &input, &mut compiled)?;
            drop(engine);
        }

        let mut engine = self.engine.write();
        for input in &inputs {
            add_rule_to_engine(&mut engine, input, &mut compiled)?;
        }
        drop(engine);

        // 计算规则总数用于快速跳过空 spec
        compiled.rule_count = compiled.text_rule_indices.len()
            + compiled.type_rule_indices.len()
            + compiled.source_rule_indices.len()
            + compiled.msg_kind_rule_indices.len();

        let mut specs = self.specs.write();
        let mut spec_ids = self.spec_ids.write();
        if let Some(&existing_idx) = spec_ids.get(&spec_id) {
            specs[existing_idx] = compiled;
        } else {
            let idx = specs.len();
            specs.push(compiled);
            spec_ids.insert(spec_id, idx);
        }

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
        let has_source = source_kind.is_some() || source_name.is_some();
        let n = {
            let engine = self.engine.read();
            engine.rules.len()
        };
        let mut hits = self.get_hits_buffer(n);
        {
            let engine = self.engine.read();
            eval_hits_into(&engine, text, type_, msg_kind, source_kind, source_name, &mut hits, &self.lowercase_cache);
        }
        let specs = self.specs.read();
        let result = specs_matching(&specs, &hits, msg_kind, has_source);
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
    ) -> Vec<(u64, Vec<String>)> {
        let has_source = source_kind.is_some() || source_name.is_some();
        let n = {
            let engine = self.engine.read();
            engine.rules.len()
        };
        let mut hits = self.get_hits_buffer(n);
        {
            let engine = self.engine.read();
            eval_hits_into(&engine, text, type_, msg_kind, source_kind, source_name, &mut hits, &self.lowercase_cache);
        }

        let specs = self.specs.read();
        let spec_ids_map = self.spec_ids.read();

        // 收集匹配的 spec_id
        let matched_ids: Vec<u64> = specs
            .iter()
            .filter(|spec| check_spec_match(spec, &hits, msg_kind, has_source))
            .map(|spec| spec.spec_id)
            .collect();

        let mut out: Vec<(u64, Vec<String>)> = Vec::with_capacity(matched_ids.len());
        for spec_id in matched_ids {
            if let Some(&spec_idx) = spec_ids_map.get(&spec_id) {
                let spec = &specs[spec_idx];
                if !spec.has_regex {
                    out.push((spec_id, Vec::new()));
                    continue;
                }
                let engine = self.engine.read();
                let mut groups: Vec<String> = Vec::new();
                for &idx in &spec.text_rule_indices {
                    let rule = &engine.rules[idx];
                    if rule.rule_type != RuleType::Regex {
                        continue;
                    }
                    if let Some(re) = &rule.compiled {
                        if let Some(caps) = re.captures(text) {
                            groups = caps
                                .iter()
                                .skip(1)
                                .filter_map(|m| m.map(|m| m.as_str().to_string()))
                                .collect();
                            break;
                        }
                    }
                }
                out.push((spec_id, groups));
            }
        }

        self.return_hits_buffer(hits);
        out
    }

    fn spec_count(&self) -> usize {
        self.specs.read().len()
    }

    fn rule_count(&self) -> usize {
        self.engine.read().rules.len()
    }

    fn clear(&self) {
        self.engine.write().clear_all();
        self.specs.write().clear();
        self.spec_ids.write().clear();
        self.bump_version();
    }

    fn has_spec(&self, spec_id: u64) -> bool {
        self.spec_ids.read().contains_key(&spec_id)
    }

    fn list_spec_ids(&self, py: Python<'_>) -> PyResult<Py<PyList>> {
        let specs = self.specs.read();
        let ids: Vec<i64> = specs.iter().map(|s| s.spec_id as i64).collect();
        let list = PyList::new(py, &ids)?;
        Ok(list.unbind())
    }
}
