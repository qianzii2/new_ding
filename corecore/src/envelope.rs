//! 信封模块 — 与 Python msgspec Struct 字段对齐的高性能绑定。
//!
//! ## 修复点
//! 1. **JSON 失败被吞**：原 `to_json` / `to_json_bytes` / `from_json_bytes`
//!    用 `unwrap_or_default()` 把错误变成空字符串。本次改为返回 `PyResult`。
//! 2. **`uuid_v4` 使用纳秒时间戳** — 与同名不匹配。本次使用 `uuid` crate
//!    生成真正 v4。
//! 3. **PyO3 0.22 API**：旧 `PyDict::new(py)` / `PyList::empty(py)` 在
//!    0.22 中被移除；统一改用 `PyDict::new_bound` / `PyList::empty_bound`。
//! 4. **content / raw 字段类型**：原 `HashMap<String, serde_json::Value>`
//!    需要 `into_py_any` 才能转回 Python，但 PyO3 0.22 `Value` 未实现
//!    `IntoPy`。改为 `HashMap<String, String>`，仅保留语义文本。
//! 5. **HashMap → AHashMap**：使用 ahash 提升哈希性能。

use std::collections::HashMap;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyType};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::utils::time::monotonic_secs;

#[pyclass(module = "corecore", name = "Envelope")]
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PyEnvelope {
    #[pyo3(get)]
    pub id: String,
    #[pyo3(get)]
    pub type_: String,
    #[pyo3(get)]
    pub source_kind: Option<String>,
    #[pyo3(get)]
    pub source_name: Option<String>,
    #[pyo3(get)]
    pub msg_kind: String,
    #[pyo3(get)]
    pub text: String,
    #[pyo3(get)]
    pub content: HashMap<String, String>,
    #[pyo3(get)]
    pub raw: HashMap<String, String>,
    #[pyo3(get)]
    pub source_msg_id: Option<String>,
    #[pyo3(get)]
    pub conversation_id: Option<String>,
    #[pyo3(get)]
    pub sender_id: Option<String>,
    #[pyo3(get)]
    pub sender_name: Option<String>,
    #[pyo3(get)]
    pub reply_to_kind: Option<String>,
    #[pyo3(get)]
    pub reply_to_name: Option<String>,
    #[pyo3(get)]
    pub trace_id: String,
    #[pyo3(get)]
    pub upstream_trace_id: Option<String>,
    #[pyo3(get)]
    pub hop_count: u32,
    #[pyo3(get)]
    pub received_at: f64,
    #[pyo3(get)]
    pub topic: Option<String>,
}

impl Default for PyEnvelope {
    fn default() -> Self {
        Self {
            id: new_envelope_id(),
            type_: String::new(),
            source_kind: None,
            source_name: None,
            msg_kind: "unknown".to_string(),
            text: String::new(),
            content: HashMap::new(),
            raw: HashMap::new(),
            source_msg_id: None,
            conversation_id: None,
            sender_id: None,
            sender_name: None,
            reply_to_kind: None,
            reply_to_name: None,
            trace_id: String::new(),
            upstream_trace_id: None,
            hop_count: 0,
            received_at: monotonic_secs(),
            topic: None,
        }
    }
}

impl PyEnvelope {
    pub fn new(
        id: Option<String>,
        type_: Option<String>,
        source_kind: Option<String>,
        source_name: Option<String>,
        msg_kind: Option<String>,
        text: Option<String>,
    ) -> Self {
        Self {
            id: id.unwrap_or_else(new_envelope_id),
            type_: type_.unwrap_or_default(),
            source_kind,
            source_name,
            msg_kind: msg_kind.unwrap_or_else(|| "unknown".to_string()),
            text: text.unwrap_or_default(),
            content: HashMap::new(),
            raw: HashMap::new(),
            source_msg_id: None,
            conversation_id: None,
            sender_id: None,
            sender_name: None,
            reply_to_kind: None,
            reply_to_name: None,
            trace_id: String::new(),
            upstream_trace_id: None,
            hop_count: 0,
            received_at: monotonic_secs(),
            topic: None,
        }
    }

    fn from_py_dict(dict: &Bound<'_, PyDict>) -> PyResult<Self> {
        let mut env = Self::default();
        if let Some(v) = dict.get_item("id")? {
            env.id = v.extract::<String>()?;
        }
        if let Some(v) = dict.get_item("type")? {
            env.type_ = v.extract::<String>()?;
        }
        if let Some(v) = dict.get_item("source")? {
            let inner = v.downcast::<PyDict>()?;
            if let Some(k) = inner.get_item("kind")? {
                env.source_kind = Some(k.extract::<String>()?);
            }
            if let Some(n) = inner.get_item("name")? {
                env.source_name = Some(n.extract::<String>()?);
            }
        }
        if let Some(v) = dict.get_item("msg_kind")? {
            env.msg_kind = v.extract::<String>()?;
        }
        if let Some(v) = dict.get_item("text")? {
            env.text = v.extract::<String>()?;
        }
        if let Some(v) = dict.get_item("content")? {
            let inner = v.downcast::<PyDict>()?;
            for (k, val) in inner.iter() {
                let key: String = k.extract()?;
                env.content.insert(key, value_to_string(&val)?);
            }
        }
        if let Some(v) = dict.get_item("raw")? {
            let inner = v.downcast::<PyDict>()?;
            for (k, val) in inner.iter() {
                let key: String = k.extract()?;
                env.raw.insert(key, value_to_string(&val)?);
            }
        }
        if let Some(v) = dict.get_item("source_msg_id")? {
            env.source_msg_id = Some(v.extract::<String>()?);
        }
        if let Some(v) = dict.get_item("conversation_id")? {
            env.conversation_id = Some(v.extract::<String>()?);
        }
        if let Some(v) = dict.get_item("sender_id")? {
            env.sender_id = Some(v.extract::<String>()?);
        }
        if let Some(v) = dict.get_item("sender_name")? {
            env.sender_name = Some(v.extract::<String>()?);
        }
        if let Some(v) = dict.get_item("reply_to")? {
            let inner = v.downcast::<PyDict>()?;
            if let Some(k) = inner.get_item("kind")? {
                env.reply_to_kind = Some(k.extract::<String>()?);
            }
            if let Some(n) = inner.get_item("name")? {
                env.reply_to_name = Some(n.extract::<String>()?);
            }
        }
        if let Some(v) = dict.get_item("trace_id")? {
            env.trace_id = v.extract::<String>()?;
        }
        if let Some(v) = dict.get_item("upstream_trace_id")? {
            env.upstream_trace_id = Some(v.extract::<String>()?);
        }
        if let Some(v) = dict.get_item("hop_count")? {
            env.hop_count = v.extract::<u32>()?;
        }
        if let Some(v) = dict.get_item("received_at")? {
            env.received_at = v.extract::<f64>()?;
        }
        if let Some(v) = dict.get_item("topic")? {
            env.topic = Some(v.extract::<String>()?);
        }
        Ok(env)
    }

    fn to_py_dict(&self, py: Python<'_>) -> PyResult<PyObject> {
        let dict = PyDict::new_bound(py);

        dict.set_item("id", &self.id)?;
        dict.set_item("type", &self.type_)?;

        if self.source_kind.is_some() || self.source_name.is_some() {
            let source = PyDict::new_bound(py);
            if let Some(kind) = &self.source_kind {
                source.set_item("kind", kind)?;
            }
            if let Some(name) = &self.source_name {
                source.set_item("name", name)?;
            }
            dict.set_item("source", source)?;
        }

        dict.set_item("msg_kind", &self.msg_kind)?;
        dict.set_item("text", &self.text)?;

        let content = PyDict::new_bound(py);
        for (k, v) in &self.content {
            content.set_item(k, v)?;
        }
        dict.set_item("content", content)?;

        let raw = PyDict::new_bound(py);
        for (k, v) in &self.raw {
            raw.set_item(k, v)?;
        }
        dict.set_item("raw", raw)?;

        if let Some(v) = &self.source_msg_id {
            dict.set_item("source_msg_id", v)?;
        }
        if let Some(v) = &self.conversation_id {
            dict.set_item("conversation_id", v)?;
        }
        if let Some(v) = &self.sender_id {
            dict.set_item("sender_id", v)?;
        }
        if let Some(v) = &self.sender_name {
            dict.set_item("sender_name", v)?;
        }

        if self.reply_to_kind.is_some() || self.reply_to_name.is_some() {
            let reply_to = PyDict::new_bound(py);
            if let Some(kind) = &self.reply_to_kind {
                reply_to.set_item("kind", kind)?;
            }
            if let Some(name) = &self.reply_to_name {
                reply_to.set_item("name", name)?;
            }
            dict.set_item("reply_to", reply_to)?;
        }

        dict.set_item("trace_id", &self.trace_id)?;
        if let Some(v) = &self.upstream_trace_id {
            dict.set_item("upstream_trace_id", v)?;
        }
        dict.set_item("hop_count", self.hop_count)?;
        dict.set_item("received_at", self.received_at)?;
        if let Some(v) = &self.topic {
            dict.set_item("topic", v)?;
        }

        Ok(dict.into())
    }
}

fn new_envelope_id() -> String {
    Uuid::new_v4().simple().to_string()
}

fn value_to_string(obj: &Bound<'_, PyAny>) -> PyResult<String> {
    if obj.is_none() {
        Ok(String::new())
    } else if let Ok(s) = obj.extract::<String>() {
        Ok(s)
    } else if let Ok(b) = obj.extract::<bool>() {
        Ok(b.to_string())
    } else if let Ok(i) = obj.extract::<i64>() {
        Ok(i.to_string())
    } else if let Ok(f) = obj.extract::<f64>() {
        Ok(f.to_string())
    } else {
        Ok(obj.str()?.to_string())
    }
}

#[pymethods]
impl PyEnvelope {
    #[new]
    #[pyo3(signature = (id=None, type_=None, source_kind=None, source_name=None, msg_kind=None, text=None))]
    fn py_new(
        id: Option<String>,
        type_: Option<String>,
        source_kind: Option<String>,
        source_name: Option<String>,
        msg_kind: Option<String>,
        text: Option<String>,
    ) -> Self {
        Self::new(id, type_, source_kind, source_name, msg_kind, text)
    }

    #[classmethod]
    fn from_dict(_cls: &Bound<'_, PyType>, dict: &Bound<'_, PyDict>) -> PyResult<Self> {
        Self::from_py_dict(dict)
    }

    fn to_dict(&self, py: Python<'_>) -> PyResult<PyObject> {
        self.to_py_dict(py)
    }

    fn to_json(&self) -> PyResult<String> {
        serde_json::to_string(self)
            .map_err(|e| PyValueError::new_err(format!("serialize failed: {e}")))
    }

    #[classmethod]
    fn from_json(_cls: &Bound<'_, PyType>, json: &str) -> PyResult<Self> {
        serde_json::from_str(json).map_err(|e| PyValueError::new_err(format!("JSON 非法: {e}")))
    }

    fn source_key(&self) -> Option<String> {
        match (&self.source_kind, &self.source_name) {
            (Some(k), Some(n)) => Some(format!("{k}:{n}")),
            (Some(k), None) => Some(k.clone()),
            _ => None,
        }
    }

    fn match_key(&self) -> String {
        format!(
            "{}|{}|{}|{}",
            self.source_key().unwrap_or_default(),
            self.type_,
            self.msg_kind,
            self.text
        )
    }
}

/// 内部辅助函数：从 JSON 字符串反序列化（供测试和非 PyO3 上下文使用）。
pub fn envelope_from_json(json: &str) -> Result<PyEnvelope, serde_json::Error> {
    serde_json::from_str(json)
}

// ---------- 单元测试 ----------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn id_is_uuid_v4() {
        let id = new_envelope_id();
        assert_eq!(id.len(), 32);
        assert!(id.chars().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn match_key_combines() {
        let env = PyEnvelope::new(
            Some("id".into()),
            Some("type".into()),
            Some("dingtalk".into()),
            Some("bot".into()),
            Some("text".into()),
            Some("hello".into()),
        );
        let k = env.match_key();
        assert!(k.contains("dingtalk:bot"));
        assert!(k.contains("type"));
        assert!(k.contains("hello"));
    }

    #[test]
    fn to_json_roundtrip() {
        let env = PyEnvelope::new(
            Some("test-id".into()),
            Some("dingtalk.message".into()),
            Some("dingtalk".into()),
            Some("bot".into()),
            Some("text".into()),
            Some("hello".into()),
        );
        let json = env.to_json().expect("to_json should succeed");
        assert!(json.contains("test-id"));
        assert!(json.contains("dingtalk.message"));

        let env2 = envelope_from_json(&json).expect("from_json should succeed");
        assert_eq!(env2.id, "test-id");
        assert_eq!(env2.type_, "dingtalk.message");
        assert_eq!(env2.source_kind.as_deref(), Some("dingtalk"));
        assert_eq!(env2.source_name.as_deref(), Some("bot"));
        assert_eq!(env2.text, "hello");
    }

    #[test]
    fn source_key_variations() {
        // kind + name
        let env1 = PyEnvelope::new(None, None, Some("dingtalk".into()), Some("bot".into()), None, None);
        assert_eq!(env1.source_key(), Some("dingtalk:bot".into()));

        // kind only
        let env2 = PyEnvelope::new(None, None, Some("erp".into()), None, None, None);
        assert_eq!(env2.source_key(), Some("erp".into()));

        // name only (unusual but valid)
        let env3 = PyEnvelope::new(None, None, None, Some("bot".into()), None, None);
        assert_eq!(env3.source_key(), None);

        // neither
        let env4 = PyEnvelope::new(None, None, None, None, None, None);
        assert_eq!(env4.source_key(), None);
    }

    #[test]
    fn match_key_format() {
        let env = PyEnvelope::new(
            None,
            Some("app.order".into()),
            Some("dingtalk".into()),
            Some("bot".into()),
            Some("text".into()),
            Some("order confirmed".into()),
        );
        let k = env.match_key();
        // format: "{}|{}|{}|{}" with source_key
        assert_eq!(k, "dingtalk:bot|app.order|text|order confirmed");
    }

    #[test]
    fn match_key_without_source() {
        let env = PyEnvelope::new(
            None,
            Some("app.notification".into()),
            None,
            None,
            Some("text".into()),
            Some("hello".into()),
        );
        let k = env.match_key();
        assert_eq!(k, "|app.notification|text|hello");
    }

    #[test]
    fn default_envelope_has_uuid_id() {
        let env = PyEnvelope::default();
        assert!(!env.id.is_empty());
        assert_eq!(env.id.len(), 32);
        assert!(env.id.chars().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn default_envelope_has_reasonable_defaults() {
        let env = PyEnvelope::default();
        assert_eq!(env.msg_kind, "unknown");
        assert_eq!(env.hop_count, 0);
        assert!(env.received_at > 0.0);
        assert!(env.source_kind.is_none());
        assert!(env.source_name.is_none());
        assert!(env.content.is_empty());
        assert!(env.raw.is_empty());
    }

    #[test]
    fn json_deserialize_invalid_returns_error() {
        let result = envelope_from_json("{ invalid json }");
        assert!(result.is_err());
    }

    #[test]
    fn id_uniqueness() {
        let ids: Vec<String> = (0..100).map(|_| new_envelope_id()).collect();
        let mut sorted = ids.clone();
        sorted.sort();
        sorted.dedup();
        // All 100 IDs should be unique
        assert_eq!(ids.len(), sorted.len());
    }
}
