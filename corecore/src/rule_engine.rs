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

use crate::utils::fast_ascii_lowercase;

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
    pub(crate) fn eval_hits(
        &self,
        text: &str,
        type_str: &str,
        msg_kind: Option<&str>,
        source_kind: Option<&str>,
        source_name: Option<&str>,
    ) -> Vec<bool> {
        let n = self.rules.len();
        let mut hits = self.result_buffer.clone();
        hits.resize(n, false);
        hits.fill(false);
        let needs_lowercase = self.needs_lowercase;
        let lowered: std::borrow::Cow<str> = if needs_lowercase {
            std::borrow::Cow::Owned(crate::utils::fast_ascii_lowercase(text))
        } else {
            std::borrow::Cow::Borrowed(text)
        };
        let has_source = source_kind.is_some() || source_name.is_some();
        for (i, rule) in self.rules.iter().enumerate() {
            hits[i] = match rule.rule_type {
                RuleType::Keyword | RuleType::Regex => rule.is_match_text(&lowered, text),
                RuleType::Type => rule.is_match_type(type_str),
                RuleType::Source => {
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
        hits
    }
}


#[pyfunction]
pub fn create_rule_engine() -> PyRuleEngine {
    PyRuleEngine::new(10_000)
}
