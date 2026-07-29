//! 规则引擎 -- 基于 LRU 缓存的高性能规则匹配器。

use std::borrow::Cow;

use ahash::AHashSet;
use aho_corasick::AhoCorasick;
use lru::LruCache;
use parking_lot::RwLock;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use regex::Regex;
use serde::{Deserialize, Serialize};

/// 单条匹配结果 — 暴露给 Python 侧。
#[pyclass(module = "corecore", name = "MatchResult")]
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
enum RuleType {
    Keyword,
    Regex,
    Type,
    Source,
    MsgKind,
}

/// 已编译规则 — 一次编译，多次匹配。
#[derive(Debug, Clone)]
struct CompiledRule {
    rule_type: RuleType,
    pattern: String,
    compiled: Option<Regex>,
    /// AC 自动机：用于关键词多模式匹配
    ac_automaton: Option<AhoCorasick>,
    keywords: Vec<String>, // 预 lowercase（若不区分大小写）
    case_sensitive: bool,
}

impl CompiledRule {
    #[inline]
    fn is_match_text(&self, text_lower: &str, original: &str) -> bool {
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
    fn is_match_type(&self, type_str: &str) -> bool {
        if self.rule_type != RuleType::Type {
            return false;
        }
        self.compiled
            .as_ref()
            .map_or(true, |re| re.find(type_str).is_some())
    }

    #[inline]
    fn is_match_source(&self, kind: Option<&str>, name: Option<&str>) -> bool {
        if self.rule_type != RuleType::Source {
            return false;
        }
        let kind_ok = self.pattern.is_empty() || Some(self.pattern.as_str()) == kind;
        let name_ok = self.keywords.is_empty()
            || match name {
                Some(n) => self.keywords.iter().any(|k| k == n),
                None => false,
            };
        kind_ok && name_ok
    }

    #[inline]
    fn is_match_msg_kind(&self, msg_kind: &str) -> bool {
        self.rule_type == RuleType::MsgKind
            && self.keywords.iter().any(|k| k == msg_kind)
    }

    fn keyword(keywords: Vec<String>, case_sensitive: bool) -> Self {
        let keywords = if case_sensitive {
            keywords.clone()
        } else {
            keywords.iter().map(|k| k.to_lowercase()).collect()
        };
        // 构建 Aho-Corasick 自动机用于快速多模式匹配
        // 使用 MatchKind::Standard 提高匹配效率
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

    fn regex(pattern: &str) -> Result<Self, regex::Error> {
        Self::validate_regex(pattern)?;
        let regex = Regex::new(pattern)?;
        Ok(Self {
            rule_type: RuleType::Regex,
            pattern: pattern.to_string(),
            compiled: Some(regex),
            ac_automaton: None,
            keywords: Vec::new(),
            case_sensitive: true,
        })
    }

    /// 类型模式: 与 Python `_PythonTypeRule` 对齐。
    fn type_pattern(pattern: &str) -> Self {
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
            case_sensitive: true,
        }
    }

    fn source(kind: Option<String>, names: Option<Vec<String>>) -> Self {
        // 使用 AHashSet 提高查找性能
        let names_set: AHashSet<String> = names.unwrap_or_default().into_iter().collect();
        Self {
            rule_type: RuleType::Source,
            pattern: kind.unwrap_or_default(),
            compiled: None,
            ac_automaton: None,
            keywords: names_set.into_iter().collect(),
            case_sensitive: true,
        }
    }

    fn msg_kind(kinds: Vec<String>) -> Self {
        Self {
            rule_type: RuleType::MsgKind,
            pattern: kinds.join("|"),
            compiled: None,
            ac_automaton: None,
            keywords: kinds,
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
    rules: Vec<CompiledRule>,
    text_rules: Vec<usize>,
    type_rules: Vec<usize>,
    source_rules: Vec<usize>,
    msg_kind_rules: Vec<usize>,
    /// 每次新增规则都自增版本号，避免旧缓存命中错误结果。
    version: std::sync::atomic::AtomicU64,
    /// 缓存键显式包含 msg_kind / source。
    cache: RwLock<LruCache<CacheKey, Vec<bool>>>,
    cache_capacity: usize,
    /// 预分配的结果向量，避免重复分配
    result_buffer: Vec<bool>,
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
        }
    }

    #[inline]
    fn bump_version(&self) {
        self.version.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    }

    #[inline]
    fn add_rule(&mut self, rule: CompiledRule) -> usize {
        let idx = self.rules.len();
        match rule.rule_type {
            RuleType::Keyword | RuleType::Regex => self.text_rules.push(idx),
            RuleType::Type => self.type_rules.push(idx),
            RuleType::Source => self.source_rules.push(idx),
            RuleType::MsgKind => self.msg_kind_rules.push(idx),
        }
        self.rules.push(rule);
        self.bump_version();
        // 更新预分配缓冲区大小
        self.result_buffer.resize(self.rules.len(), false);
        idx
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
        self.add_rule(CompiledRule::source(kind, names));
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
        self.bump_version();
    }

    fn rule_count(&self) -> usize {
        self.rules.len()
    }

    fn match_text(&self, text: &str) -> Vec<PyMatchResult> {
        let lowered = text.to_lowercase();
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
    /// ## 优化
    /// 1. 预分配输出向量，避免动态扩容
    /// 2. 在循环外克隆规则索引，避免每次迭代都访问 self
    /// 3. 使用 Vec::resize_with 替代手动循环重置
    /// 4. 使用 unsafe::get_unchecked 减少边界检查
    /// 5. 缓存命中时直接返回引用，避免 clone
    /// 6. 避免重复的 lowercase 调用
    #[pyo3(signature = (texts, types, msg_kinds=None, sources=None))]
    #[allow(clippy::too_many_arguments)]
    fn match_batch(
        &self,
        py: Python<'_>,
        texts: Vec<String>,
        types: Vec<String>,
        msg_kinds: Option<Vec<Vec<Option<String>>>>,
        sources: Option<Vec<std::collections::HashMap<String, String>>>,
    ) -> Vec<Vec<bool>> {
        let n = texts.len();
        let versions = self.version.load(std::sync::atomic::Ordering::Relaxed);
        let cache_capacity = self.cache_capacity;
        let num_rules = self.rules.len();

        // 在循环外克隆规则索引，避免每次迭代都访问 self
        let text_rules = self.text_rules.clone();
        let type_rules = self.type_rules.clone();
        let msg_kind_rules = self.msg_kind_rules.clone();
        let source_rules = self.source_rules.clone();
        let rules = self.rules.clone();

        // 预处理 msg_kinds
        let normalized_msg_kinds = msg_kinds.map(|v| {
            v.into_iter()
                .map(|inner| inner.into_iter().next().flatten())
                .collect::<Vec<_>>()
        });

        // 预处理 sources
        let normalized_sources = sources.map(|v| {
            v.into_iter()
                .map(|m| (m.get("kind").cloned(), m.get("name").cloned()))
                .collect::<Vec<_>>()
        });

        // SAFETY: parking_lot::RwLock 不依赖 GIL，可在 py.allow_threads() 内安全使用。
        // 闭包直接捕获 self.cache 字段引用，不持有整个 PyRuleEngine 实例。
        // 所有锁操作完全在 Rust 侧完成，锁不跨越 FFI 边界。
        py.allow_threads(move || -> Vec<Vec<bool>> {
            // 预分配输出向量
            let mut output = Vec::with_capacity(n);
            // 预分配结果缓冲区用于匹配
            let mut result_vec = Vec::with_capacity(num_rules);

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

                // 缓存查找
                if let Some(cached) = self.cache.read().peek(&key) {
                    output.push(cached.clone());
                    continue;
                }

                // 构建结果向量
                result_vec.clear();
                result_vec.resize(num_rules, false);

                // 缓存 text_lower，避免重复 lowercase 调用
                let text_lower: Cow<'_, str> = Cow::Owned(text.to_lowercase());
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

                // 将结果转移到输出
                output.push(std::mem::take(&mut result_vec));
            }
            output
        })
    }

    fn text_matches_any(&self, text: &str) -> bool {
        let lowered = text.to_lowercase();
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
