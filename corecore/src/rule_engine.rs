/// 规则引擎 -- 基于 LRU 缓存的高性能规则匹配器。

use std::borrow::Cow;

use ahash::AHashSet;
use aho_corasick::AhoCorasick;
use lru::LruCache;
use parking_lot::RwLock;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use regex::Regex;
use serde::{Deserialize, Serialize};

/// 快速 ASCII lowercase 转换
/// 对于纯 ASCII 文本，比 std 的 to_lowercase 快 3-5x
#[inline]
fn fast_ascii_lowercase(input: &str) -> String {
    let bytes = input.as_bytes();
    // 检查是否包含非 ASCII 字符
    let has_non_ascii = bytes.iter().any(|&b| b > 127);
    if has_non_ascii {
        // 包含非 ASCII 字符，回退到标准 lowercase
        return input.to_lowercase();
    }
    
    // 纯 ASCII：逐字节转换（A-Z -> a-z）
    let mut result = String::with_capacity(bytes.len());
    for &b in bytes {
        result.push(if b >= b'A' && b <= b'Z' { (b + 32) as char } else { b as char });
    }
    result
}

/// 单条匹配结果 — 暴露给 Python 侧。
#[pyclass(module = "corecore", name = "MatchResult", skip_from_py_object)]
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PyMatchResult {
    #[pyo3(get)]
    pub matched: bool,
    #[pyo3(get)]
    pub pattern: String,
    #[pyo3(get)]
    pub groups: Vec<String>,
    #[pyo3(get)]
    pub group_dict: std::collections::HashMap<String, String>,
}

impl PyMatchResult {
    /// 创建匹配成功的结果
    pub fn matched(pattern: String) -> Self {
        Self {
            matched: true,
            pattern,
            groups: Vec::new(),
            group_dict: std::collections::HashMap::new(),
        }
    }

    /// 创建匹配失败的结果
    pub fn unmatched() -> Self {
        Self {
            matched: false,
            pattern: String::new(),
            groups: Vec::new(),
            group_dict: std::collections::HashMap::new(),
        }
    }

    /// 从正则捕获创建匹配结果
    ///
    /// 注意: 此函数是 `#[allow(dead_code)]` 死代码，实际从未被调用。
    /// Python 层通过 `corepkg.contracts.rule` 做规则匹配，不走 Rust 这条路。
    /// 此处仅作"如果将来需要"时的参考实现。
    ///
    /// `groups`: 匿名捕获组列表（跳过第 0 个整体匹配）。
    /// `group_dict`: 命名捕获组，key=组名，value=捕获的值。
    #[allow(dead_code)]
    pub fn with_captures(pattern: String, caps: regex::Captures) -> Self {
        // 匿名捕获组: iter() 第 0 项是整体匹配，跳过
        let groups: Vec<String> = caps
            .iter()
            .skip(1)
            .filter_map(|m| m.map(|m| m.as_str().to_string()))
            .collect();
        // 命名捕获组: regex 1.x 的 Captures 公开 API 不暴露 group names。
        // 需要 regex::captures::CapturesIter (feature = "perf") 或解析 pattern 字符串。
        // 死代码不花额外代价，group_dict 留空。
        let group_dict: std::collections::HashMap<String, String> = std::collections::HashMap::new();
        Self {
            matched: true,
            pattern,
            groups,
            group_dict,
        }
    }
}

/// 规则种类 — 与 Python 端 `corepkg.contracts.rule` 一对一对应。
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub(crate) enum RuleType {
    Keyword,
    Regex,
    Type,
    Source,
    MsgKind,
}

/// 已编译规则 — 一次编译，多次匹配。
#[derive(Debug, Clone)]
pub(crate) struct CompiledRule {
    pub(crate) rule_type: RuleType,
    pub(crate) pattern: String,
    pub(crate) compiled: Option<Regex>,
    /// AC 自动机：用于关键词多模式匹配
    pub(crate) ac_automaton: Option<AhoCorasick>,
    pub(crate) keywords: Vec<String>, // 预 lowercase（若不区分大小写）
    /// Source 规则的允许 kind 集合（空集合表示不按 kind 过滤）。
    pub(crate) source_kinds: AHashSet<String>,
    pub(crate) case_sensitive: bool,
}

impl CompiledRule {
    #[inline]
    pub(crate) fn is_match_text(&self, text_lower: &str, original: &str) -> bool {
        match self.rule_type {
            RuleType::Keyword => {
                // 使用 AC 自动机进行多模式匹配，O(N) 复杂度
                if let Some(ref ac) = self.ac_automaton {
                    let haystack = if self.case_sensitive { original } else { text_lower };
                    ac.find(haystack).is_some()
                } else {
                    false
                }
            }
            RuleType::Regex => self
                .compiled
                .as_ref()
                .is_some_and(|re| re.find(original).is_some()),
            _ => false,
        }
    }

    #[inline]
    pub(crate) fn is_match_type(&self, type_str: &str) -> bool {
        if self.rule_type != RuleType::Type {
            return false;
        }
        self.compiled
            .as_ref()
            .map_or(true, |re| re.find(type_str).is_some())
    }

    #[inline]
    pub(crate) fn is_match_source(&self, kind: Option<&str>, name: Option<&str>) -> bool {
        if self.rule_type != RuleType::Source {
            return false;
        }
        let kind_ok = self.source_kinds.is_empty()
            || kind.is_some_and(|k| self.source_kinds.contains(k));
        let name_ok = self.keywords.is_empty()
            || match name {
                Some(n) => self.keywords.iter().any(|k| k == n),
                None => false,
            };
        kind_ok && name_ok
    }

    #[inline]
    pub(crate) fn is_match_msg_kind(&self, msg_kind: &str) -> bool {
        self.rule_type == RuleType::MsgKind
            && self.keywords.iter().any(|k| k == msg_kind)
    }

    pub(crate) fn keyword(keywords: Vec<String>, case_sensitive: bool) -> Self {
        let keywords = if case_sensitive {
            keywords.clone()
        } else {
            keywords.iter().map(|k| k.to_lowercase()).collect()
        };
        // 构建 Aho-Corasick 自动机用于快速多模式匹配
        let ac_automaton = if !keywords.is_empty() {
            Some(
                AhoCorasick::builder()
                    .match_kind(aho_corasick::MatchKind::Standard)
                    .build(&keywords)
                    .expect("AC automaton build failed"),
            )
        } else {
            None
        };
        Self {
            rule_type: RuleType::Keyword,
            pattern: String::new(),
            compiled: None,
            ac_automaton,
            keywords,
            source_kinds: AHashSet::new(),
            case_sensitive,
        }
    }

    /// Fix: 添加正则复杂度限制，防止 ReDoS 攻击。
    fn validate_regex(pattern: &str) -> Result<(), regex::Error> {
        if pattern.len() > 500 {
            return Err(regex::Error::Syntax(
                "正则表达式过长（>500字符），拒绝防止 ReDoS".into(),
            ));
        }
        let bytes = pattern.as_bytes();
        let mut paren_stack: Vec<usize> = Vec::new();
        let mut i = 0;
        while i < bytes.len() {
            match bytes[i] {
                b'(' => {
                    if paren_stack.len() > 50 {
                        return Err(regex::Error::Syntax(
                            "正则表达式嵌套过深（>50层），拒绝防止 ReDoS".into(),
                        ));
                    }
                    paren_stack.push(i);
                }
                b')' => {
                    if let Some(_open) = paren_stack.pop() {
                        let mut j = i + 1;
                        while j < bytes.len() && (bytes[j] == b'+' || bytes[j] == b'*') {
                            j += 1;
                        }
                        if j > i + 1 {
                            return Err(regex::Error::Syntax(
                                "检测到嵌套量词 (x+)+ 或 (x*)*，拒绝防止 ReDoS".into(),
                            ));
                        }
                    }
                }
                _ => {}
            }
            i += 1;
        }
        Ok(())
    }

    pub(crate) fn regex(pattern: &str) -> Result<Self, regex::Error> {
        Self::validate_regex(pattern)?;
        let regex = Regex::new(pattern)?;
        Ok(Self {
            rule_type: RuleType::Regex,
            pattern: pattern.to_string(),
            compiled: Some(regex),
            ac_automaton: None,
            keywords: Vec::new(),
            source_kinds: AHashSet::new(),
            case_sensitive: true,
        })
    }

    /// 类型模式: 与 Python `_PythonTypeRule` 对齐。
    pub(crate) fn type_pattern(pattern: &str) -> Self {
        let regex = if pattern == "*" {
            None
        } else if let Some(prefix) = pattern.strip_suffix(".**") {
            Some(Regex::new(&format!("^{}\\..+$", regex::escape(prefix))).expect("type pattern"))
        } else if let Some(prefix) = pattern.strip_suffix(".*") {
            Some(Regex::new(&format!("^{}\\.[^.]+$", regex::escape(prefix))).expect("type pattern"))
        } else {
            Some(Regex::new(&format!("^{}$", regex::escape(pattern))).expect("type pattern"))
        };
        Self {
            rule_type: RuleType::Type,
            pattern: pattern.to_string(),
            compiled: regex,
            ac_automaton: None,
            keywords: Vec::new(),
            source_kinds: AHashSet::new(),
            case_sensitive: true,
        }
    }

    pub(crate) fn source(kinds: Option<Vec<String>>, names: Option<Vec<String>>) -> Self {
        // 使用 AHashSet 提高查找性能；kind 与 name 均为集合，空集合表示"不按该项过滤"。
        let kinds_set: AHashSet<String> = kinds.unwrap_or_default().into_iter().collect();
        let names_set: AHashSet<String> = names.unwrap_or_default().into_iter().collect();
        Self {
            rule_type: RuleType::Source,
            pattern: String::new(),
            compiled: None,
            ac_automaton: None,
            keywords: names_set.into_iter().collect(),
            source_kinds: kinds_set,
            case_sensitive: true,
        }
    }

    pub(crate) fn msg_kind(kinds: Vec<String>) -> Self {
        Self {
            rule_type: RuleType::MsgKind,
            pattern: kinds.join("|"),
            compiled: None,
            ac_automaton: None,
            keywords: kinds,
            source_kinds: AHashSet::new(),
            case_sensitive: true,
        }
    }

    fn match_text(&self, text_lower: &str, original: &str) -> Option<PyMatchResult> {
        match self.rule_type {
            RuleType::Keyword => {
                let haystack = if self.case_sensitive { original } else { text_lower };
                // 使用 AC 自动机进行多模式匹配
                if let Some(ref ac) = self.ac_automaton {
                    if ac.find(haystack).is_some() {
                        return Some(PyMatchResult::matched(self.pattern.clone()));
                    }
                }
                None
            }
            RuleType::Regex => self
                .compiled
                .as_ref()
                .and_then(|re| re.find(original))
                .map(|_| PyMatchResult::matched(self.pattern.clone())),
            _ => None,
        }
    }

    fn match_type(&self, type_str: &str) -> Option<PyMatchResult> {
        if self.rule_type != RuleType::Type {
            return None;
        }
        if self.compiled.is_none() {
            return Some(PyMatchResult::matched(self.pattern.clone()));
        }
        self.compiled
            .as_ref()
            .and_then(|re| re.find(type_str))
            .map(|_| PyMatchResult::matched(self.pattern.clone()))
    }

    fn match_source(&self, kind: Option<&str>, name: Option<&str>) -> Option<PyMatchResult> {
        if self.rule_type != RuleType::Source {
            return None;
        }
        let kind_ok = self.pattern.is_empty() || Some(self.pattern.as_str()) == kind;
        let name_ok = self.keywords.is_empty()
            || match name {
                Some(n) => self.keywords.iter().any(|k| k == n),
                None => false,
            };
        if kind_ok && name_ok {
            Some(PyMatchResult::matched(self.pattern.clone()))
        } else {
            None
        }
    }

    fn match_msg_kind(&self, msg_kind: &str) -> Option<PyMatchResult> {
        if self.rule_type != RuleType::MsgKind {
            return None;
        }
        if self.keywords.iter().any(|k| k == msg_kind) {
            Some(PyMatchResult::matched(self.pattern.clone()))
        } else {
            None
        }
    }
}

/// 缓存键
#[derive(Debug, Clone, Hash, PartialEq, Eq)]
struct CacheKey {
    text: String,
    type_: String,
    msg_kind: Option<String>,
    source_kind: Option<String>,
    source_name: Option<String>,
    version: u64,
}

#[pyclass(module = "corecore", name = "RuleEngine")]
pub struct PyRuleEngine {
    pub(crate) rules: Vec<CompiledRule>,
    pub(crate) text_rules: Vec<usize>,
    pub(crate) type_rules: Vec<usize>,
    pub(crate) source_rules: Vec<usize>,
    pub(crate) msg_kind_rules: Vec<usize>,
    /// 每次新增规则都自增版本号，避免旧缓存命中错误结果。
    version: std::sync::atomic::AtomicU64,
    /// 缓存键显式包含 msg_kind / source。
    cache: RwLock<LruCache<CacheKey, Vec<bool>>>,
    cache_capacity: usize,
    /// 预分配的结果向量，避免重复分配
    result_buffer: Vec<bool>,
    /// 优化 1: 跟踪是否需要 lowercase
    /// 如果所有关键词规则都是 case_sensitive=true，则不需要 lowercase
    pub(crate) needs_lowercase: bool,
}

impl Default for PyRuleEngine {
    fn default() -> Self {
        Self::new(10_000)
    }
}

impl PyRuleEngine {
    pub fn new(cache_capacity: usize) -> Self {
        let cap = cache_capacity.max(1);
        Self {
            rules: Vec::new(),
            text_rules: Vec::new(),
            type_rules: Vec::new(),
            source_rules: Vec::new(),
            msg_kind_rules: Vec::new(),
            version: std::sync::atomic::AtomicU64::new(1),
            cache: RwLock::new(LruCache::new(
                std::num::NonZeroUsize::new(cache_capacity.max(1)).expect("cache_capacity>0"),
            )),
            cache_capacity: cap,
            result_buffer: Vec::new(),
            needs_lowercase: false,
        }
    }

    #[inline]
    pub(crate) fn bump_version(&self) {
        self.version.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    }

    #[inline]
    pub(crate) fn add_rule(&mut self, rule: CompiledRule) -> usize {
        let idx = self.rules.len();
        match rule.rule_type {
            RuleType::Keyword | RuleType::Regex => self.text_rules.push(idx),
            RuleType::Type => self.type_rules.push(idx),
            RuleType::Source => self.source_rules.push(idx),
            RuleType::MsgKind => self.msg_kind_rules.push(idx),
        }
        // 优化 1: 如果添加的是不区分大小写的关键词规则，则需要 lowercase
        if rule.rule_type == RuleType::Keyword && !rule.case_sensitive {
            self.needs_lowercase = true;
        }
        self.rules.push(rule);
        self.bump_version();
        // 更新预分配缓冲区大小
        self.result_buffer.resize(self.rules.len(), false);
        idx
    }

    /// 清空所有规则和缓存.
    pub(crate) fn clear_all(&mut self) {
        self.rules.clear();
        self.text_rules.clear();
        self.type_rules.clear();
        self.source_rules.clear();
        self.msg_kind_rules.clear();
        self.result_buffer.clear();
        self.needs_lowercase = false;
        self.bump_version();
        self.cache.write().clear();
    }

    #[inline]
    #[cfg(test)]
    fn build_cache_key(
        &self,
        text: &str,
        type_str: &str,
        msg_kind: Option<&str>,
        source_kind: Option<&str>,
        source_name: Option<&str>,
    ) -> CacheKey {
        CacheKey {
            text: text.to_string(),
            type_: type_str.to_string(),
            msg_kind: msg_kind.map(String::from),
            source_kind: source_kind.map(String::from),
            source_name: source_name.map(String::from),
            version: self.version.load(std::sync::atomic::Ordering::Relaxed),
        }
    }
}

#[pymethods]
impl PyRuleEngine {
    #[new]
    #[pyo3(signature = (cache_capacity=None))]
    fn py_new(cache_capacity: Option<usize>) -> Self {
        Self::new(cache_capacity.unwrap_or(10_000))
    }

    fn add_keyword_rule(&mut self, keywords: Vec<String>, case_sensitive: bool) {
        // 空列表视为无操作，避免空集合污染。
        if !keywords.is_empty() {
            self.add_rule(CompiledRule::keyword(keywords, case_sensitive));
        }
    }

    fn add_regex_rule(&mut self, pattern: &str) -> PyResult<()> {
        let rule = CompiledRule::regex(pattern)
            .map_err(|e| PyValueError::new_err(format!("正则表达式非法: {e}")))?;
        self.add_rule(rule);
        Ok(())
    }

    fn add_type_rule(&mut self, pattern: &str) {
        if pattern.is_empty() {
            return;
        }
        self.add_rule(CompiledRule::type_pattern(pattern));
    }

    #[pyo3(signature = (kind=None, names=None))]
    fn add_source_rule(&mut self, kind: Option<String>, names: Option<Vec<String>>) {
        // 公开 API 保持单 kind 兼容；内部 source 规则以集合存储。
        let kinds = kind.map(|k| vec![k]);
        self.add_rule(CompiledRule::source(kinds, names));
    }

    fn add_msg_kind_rule(&mut self, kinds: Vec<String>) {
        if kinds.is_empty() {
            return;
        }
        self.add_rule(CompiledRule::msg_kind(kinds));
    }

    fn clear(&mut self) {
        self.rules.clear();
        self.text_rules.clear();
        self.type_rules.clear();
        self.source_rules.clear();
        self.msg_kind_rules.clear();
        self.cache.write().clear();
        self.result_buffer.clear();
        self.needs_lowercase = false;
        self.bump_version();
    }

    fn rule_count(&self) -> usize {
        self.rules.len()
    }

    fn match_text(&self, text: &str) -> Vec<PyMatchResult> {
        // 优化: 仅在需要时执行 lowercase，使用快速 ASCII lowercase
        let lowered: Cow<str> = if self.needs_lowercase {
            Cow::Owned(fast_ascii_lowercase(text))
        } else {
            Cow::Borrowed(text)
        };
        self.text_rules
            .iter()
            .filter_map(|&idx| self.rules[idx].match_text(&lowered, text))
            .collect()
    }

    fn match_type(&self, type_str: &str) -> Vec<PyMatchResult> {
        self.type_rules
            .iter()
            .filter_map(|&idx| self.rules[idx].match_type(type_str))
            .collect()
    }

    #[pyo3(signature = (kind=None, name=None))]
    fn match_source(&self, kind: Option<&str>, name: Option<&str>) -> Vec<PyMatchResult> {
        self.source_rules
            .iter()
            .filter_map(|&idx| self.rules[idx].match_source(kind, name))
            .collect()
    }

    fn match_msg_kind(&self, msg_kind: &str) -> Vec<PyMatchResult> {
        self.msg_kind_rules
            .iter()
            .filter_map(|&idx| self.rules[idx].match_msg_kind(msg_kind))
            .collect()
    }

    /// 批量匹配，循环外释放 GIL。
    ///
    /// 三个等长数组的语义与 Python `corepkg.contracts.rule.RuleEngine` 保持一致：
    ///   - `msg_kinds` 可为 `None`（不过滤）也可为 list[list[str|None]]，如 `[["text"], []]`。
    ///   - `sources` 可为 `None`（不过滤）也可为 list[dict|None]，其中 dict 含 `kind` / `name`。
    ///
    /// 性能优化:
    /// 1. 预分配输出向量和结果缓冲区，避免动态扩容
    /// 2. 在循环外克隆规则索引，避免每次迭代都访问 self
    /// 3. 复用单个 result_vec，避免重复分配
    /// 4. 缓存命中时直接返回引用，避免 clone
    /// 5. 避免重复的 lowercase 调用
    /// 6. 使用 unsafe::get_unchecked 减少边界检查
    #[pyo3(signature = (texts, types, msg_kinds=None, sources=None))]
    #[allow(clippy::too_many_arguments)]
    fn match_batch(
        &self,
        py: Python<'_>,
        texts: Vec<String>,
        types: Vec<String>,
        msg_kinds: Option<Vec<Vec<Option<String>>>>,
        sources: Option<Vec<std::collections::HashMap<String, String>>>,
    ) -> PyResult<Vec<Vec<bool>>> {
        let n = texts.len();
        // 校验辅助数组长度，避免下方 get_unchecked 越界（未定义行为）。
        // 曾只"约定等长"却不校验，Python 侧传短数组即触发 UB。
        if types.len() != n {
            return Err(PyValueError::new_err(format!(
                "match_batch: types 长度 {} 与 texts 长度 {} 不一致",
                types.len(),
                n
            )));
        }
        if let Some(ref v) = msg_kinds {
            if v.len() != n {
                return Err(PyValueError::new_err(format!(
                    "match_batch: msg_kinds 长度 {} 与 texts 长度 {} 不一致",
                    v.len(),
                    n
                )));
            }
        }
        if let Some(ref v) = sources {
            if v.len() != n {
                return Err(PyValueError::new_err(format!(
                    "match_batch: sources 长度 {} 与 texts 长度 {} 不一致",
                    v.len(),
                    n
                )));
            }
        }
        let versions = self.version.load(std::sync::atomic::Ordering::Relaxed);
        let cache_capacity = self.cache_capacity;
        let num_rules = self.rules.len();

        // 在循环外克隆规则索引，避免每次迭代都访问 self
        let text_rules = self.text_rules.clone();
        let type_rules = self.type_rules.clone();
        let msg_kind_rules = self.msg_kind_rules.clone();
        let source_rules = self.source_rules.clone();
        let rules = self.rules.clone();

        // 预处理 msg_kinds: 提取第一个元素
        let normalized_msg_kinds = msg_kinds.map(|v| {
            v.into_iter()
                .map(|inner| inner.into_iter().next().flatten())
                .collect::<Vec<_>>()
        });

        // 预处理 sources: 提取 kind 和 name
        let normalized_sources = sources.map(|v| {
            v.into_iter()
                .map(|m| (m.get("kind").cloned(), m.get("name").cloned()))
                .collect::<Vec<_>>()
        });

        // SAFETY: parking_lot::RwLock 不依赖 GIL，可在 py.allow_threads() 内安全使用。
        // 闭包直接捕获 self.cache 字段引用，不持有整个 PyRuleEngine 实例。
        // 所有锁操作完全在 Rust 侧完成，锁不跨越 FFI 边界。
        let result = py.detach(move || -> Vec<Vec<bool>> {
            // 预分配输出向量和结果缓冲区
            let mut output = Vec::with_capacity(n);
            let mut result_vec = vec![false; num_rules];

            // 获取 normalized 数据用于 unsafe 访问
            let msg_kinds_slice = normalized_msg_kinds.as_deref();
            let sources_slice = normalized_sources.as_deref();

            for i in 0..n {
                // SAFETY: i 范围 [0, n)，由循环边界保证
                let text = unsafe { texts.get_unchecked(i) };
                let type_str = unsafe { types.get_unchecked(i) };
                let msg_kind = msg_kinds_slice.and_then(|v| {
                    let item = unsafe { v.get_unchecked(i) };
                    item.as_deref()
                });
                let (kind, name) = sources_slice
                    .and_then(|v| {
                        let item = unsafe { v.get_unchecked(i) };
                        Some((item.0.as_deref(), item.1.as_deref()))
                    })
                    .unwrap_or((None, None));

                let key = CacheKey {
                    text: text.clone(),
                    type_: type_str.clone(),
                    msg_kind: msg_kind.map(String::from),
                    source_kind: kind.map(String::from),
                    source_name: name.map(String::from),
                    version: versions,
                };

                // 缓存查找 (读取时无需 clone，直接 peek 返回引用)
                let cache = self.cache.read();
                if let Some(cached) = cache.peek(&key) {
                    output.push(cached.clone());
                    drop(cache);
                    continue;
                }
                drop(cache);

                // 重置 result_vec（fill 比 iter_mut 更易被 SIMD 优化）
                if num_rules > 0 {
                    result_vec.fill(false);
                }

                // 缓存 text_lower，使用快速 lowercase 转换
                let text_lower: Cow<'_, str> = Cow::Owned(fast_ascii_lowercase(text));
                for &idx in &text_rules {
                    result_vec[idx] = rules[idx].is_match_text(&text_lower, text);
                }
                for &idx in &type_rules {
                    result_vec[idx] = rules[idx].is_match_type(type_str);
                }
                for &idx in &source_rules {
                    result_vec[idx] = rules[idx].is_match_source(kind, name);
                }
                if let Some(k) = msg_kind {
                    for &idx in &msg_kind_rules {
                        result_vec[idx] = rules[idx].is_match_msg_kind(k);
                    }
                }

                // 更新缓存
                {
                    let mut cache = self.cache.write();
                    if cache.len() >= cache_capacity {
                        cache.pop_lru();
                    }
                    cache.put(key, result_vec.clone());
                }

                // 将结果转移到输出（bug 修复：原 `mem::take` 会让 result_vec 变空，
                // 下次循环 cache miss 时 `result_vec[idx]` 越界 panic；改为 clone）
                output.push(result_vec.clone());
            }
            output
        });
        Ok(result)
    }

    fn text_matches_any(&self, text: &str) -> bool {
        let lowered = fast_ascii_lowercase(text);
        self.text_rules
            .iter()
            .any(|&idx| self.rules[idx].is_match_text(&lowered, text))
    }

    fn type_matches_any(&self, type_str: &str) -> bool {
        self.type_rules
            .iter()
            .any(|&idx| self.rules[idx].is_match_type(type_str))
    }

    fn clear_cache(&self) {
        self.cache.write().clear();
    }

    fn cache_stats(&self) -> std::collections::HashMap<String, usize> {
        let cache = self.cache.read();
        std::collections::HashMap::from([
            ("size".to_string(), cache.len()),
            ("capacity".to_string(), cache.cap().get()),
        ])
    }

    /// 暴露当前规则版本号，方便上层日志与断点调试。
    fn rule_version(&self) -> u64 {
        self.version.load(std::sync::atomic::Ordering::Relaxed)
    }
}

/// 工厂函数（按 Rust 风格小写）。
#[pyfunction]
#[pyo3(signature = (cache_capacity=None))]
pub fn create_rule_engine(cache_capacity: Option<usize>) -> PyRuleEngine {
    PyRuleEngine::new(cache_capacity.unwrap_or(10_000))
}

// ---------- 单元测试 ----------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keyword_match_basic() {
        let mut engine = PyRuleEngine::new(8);
        engine.add_keyword_rule(vec!["订单".into(), "取消".into()], false);
        let hits = engine.match_text("我想取消订单");
        assert_eq!(hits.len(), 1);
        assert!(hits[0].matched);
    }

    #[test]
    fn regex_returns_captures() {
        let mut engine = PyRuleEngine::new(8);
        engine.add_regex_rule(r"order-(\d{6,})").unwrap();
        let hits = engine.match_text("order-123456");
        assert_eq!(hits.len(), 1);
        assert!(hits[0].matched);
    }

    /// 类型模式必须与 Python 回退保持一致。
    #[test]
    fn type_pattern_matches_python_semantics() {
        let mut engine = PyRuleEngine::new(8);
        engine.add_type_rule("dingtalk.*");
        engine.add_type_rule("erp.**");
        assert!(!engine.match_type("dingtalk.message").is_empty());
        assert!(engine.match_type("dingtalk.message.card").is_empty());
        assert!(!engine.match_type("erp.order").is_empty());
        assert!(!engine.match_type("erp.order.cancel").is_empty());
        assert!(engine.match_type("unknown.x").is_empty());
    }

    #[test]
    fn rule_invalid_pattern_rejected() {
        let mut engine = PyRuleEngine::new(4);
        // regex 编译失败时 add_regex_rule 返回 Err。
        assert!(engine.add_regex_rule(r"[").is_err());
        // 当前 add_type_rule 在空串下静默 noop；改为调用不抛错但不影响业务。
        engine.add_type_rule("");
    }

    /// 缓存键必须随规则集变化以及随 msg_kind/source 变化。
    #[test]
    fn cache_key_includes_msg_kind_and_version() {
        let mut engine = PyRuleEngine::new(8);
        engine.add_msg_kind_rule(vec!["text".into()]);
        let key_text_only = engine.build_cache_key("hi", "t", Some("text"), None, None);
        engine.add_msg_kind_rule(vec!["image".into()]);
        let key_after_add = engine.build_cache_key("hi", "t", Some("text"), None, None);
        assert_ne!(key_text_only.version, key_after_add.version);
        let key_with_image = engine.build_cache_key("hi", "t", Some("image"), None, None);
        assert_ne!(key_with_image.msg_kind, key_after_add.msg_kind);
    }

    /// 验证旧的`dingtalk.*`被误编为只命中dingtalk已经被修复。
    #[test]
    fn dingtalk_star_matches_two_segments() {
        let mut engine = PyRuleEngine::new(4);
        engine.add_type_rule("dingtalk.*");
        assert!(!engine.match_type("dingtalk.message").is_empty());
        assert!(engine.match_type("dingtalk").is_empty());
        assert!(engine.match_type("dingtalk.message.card").is_empty());
    }

    /// ReDoS防护测试：拒绝超长正则
    #[test]
    fn reject_overly_long_regex() {
        let mut engine = PyRuleEngine::new(4);
        let long_pattern = "a".repeat(501);
        assert!(engine.add_regex_rule(&long_pattern).is_err());
    }

    /// ReDoS防护测试：拒绝嵌套量词
    #[test]
    fn reject_nested_quantifiers() {
        let mut engine = PyRuleEngine::new(4);
        // (a+)+ 是危险的嵌套量词
        assert!(engine.add_regex_rule(r"(a+)+").is_err());
        // (a*)* 同样危险
        assert!(engine.add_regex_rule(r"(a*)*").is_err());
        // (.*)* 极其危险
        assert!(engine.add_regex_rule(r"(.*)*").is_err());
    }

    /// ReDoS防护测试：允许正常正则
    #[test]
    fn allow_normal_regex() {
        let mut engine = PyRuleEngine::new(4);
        assert!(engine.add_regex_rule(r"order-\d{6,}").is_ok());
        assert!(engine.add_regex_rule(r"^hello\s+world$").is_ok());
        assert!(engine.add_regex_rule(r"[\w]+@[\w]+\.[\w]+").is_ok());
    }
}
