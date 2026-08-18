//! Envelope Builder -- 高性能 Dingtalk/ERP message 解析器.
//!
//! pyo3 0.22 API: 使用 Bound<'_, PyDict> 作为参数类型.
//!
//! 注: 本模块尚未接入生产路径 (生产仍走纯 Python), 仅由契约测试锚定; 接线前须
//! 保证与 Python 实现语义一致 (尤其 dingtalk 的 reply_to 复合编码), 勿误删.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use serde_json::Value;

/// 已解析的 envelope 字段.
#[pyclass(module = "corecore", name = "ParsedEnvelope")]
pub struct PyParsedEnvelope {
    #[pyo3(get)]
    pub type_: String,
    #[pyo3(get)]
    pub msg_kind: String,
    #[pyo3(get)]
    pub text: String,
    #[pyo3(get)]
    pub source_msg_id: Option<String>,
    #[pyo3(get)]
    pub sender_id: Option<String>,
    #[pyo3(get)]
    pub sender_name: Option<String>,
    #[pyo3(get)]
    pub extra: Vec<(String, String)>,
}

#[pymethods]
impl PyParsedEnvelope {
    #[new]
    #[pyo3(signature = (type_, msg_kind, text, source_msg_id, sender_id, sender_name, extra))]
    fn py_new(
        type_: String,
        msg_kind: String,
        text: String,
        source_msg_id: Option<String>,
        sender_id: Option<String>,
        sender_name: Option<String>,
        extra: Vec<(String, String)>,
    ) -> Self {
        Self {
            type_,
            msg_kind,
            text,
            source_msg_id,
            sender_id,
            sender_name,
            extra,
        }
    }
}

/// 钉钉消息解析器.
#[pyclass(module = "corecore", name = "DingtalkMessageParser")]
pub struct PyDingtalkMessageParser {
    text_keys: Vec<String>,
    #[allow(dead_code)]
    sender_keys: Vec<String>,
}

impl PyDingtalkMessageParser {
    /// 从 PyDict 提取字符串字段.
    fn dict_get_str(dict: &Bound<'_, PyDict>, key: &str) -> Option<String> {
        dict.get_item(key).ok().flatten().and_then(|v| v.extract().ok())
    }

    /// 从 PyAny 提取嵌套路径 (e.g. "text.content").
    fn extract_nested(any: &Bound<'_, PyAny>, path: &str) -> Option<String> {
        let parts: Vec<&str> = path.split('.').collect();
        let mut current: Option<Bound<'_, PyAny>> = Some(any.clone());
        for part in parts {
            if let Some(c) = current {
                match c.get_item(part) {
                    Ok(v) => current = Some(v),
                    Err(_) => return None,
                }
            } else {
                return None;
            }
        }
        current.and_then(|c| c.extract::<String>().ok())
    }

    fn parse_dict_impl(&self, dict: &Bound<'_, PyDict>) -> PyResult<PyParsedEnvelope> {
        // text: 先尝试嵌套路径
        let mut text = String::new();
        for key in &self.text_keys {
            if let Some(t) = Self::extract_nested(dict.as_any(), key) {
                let trimmed = t.trim();
                if !trimmed.is_empty() {
                    text = trimmed.to_string();
                    break;
                }
            }
        }
        if text.is_empty() {
            text = Self::dict_get_str(dict, "text").unwrap_or_default();
        }

        let msgtype = Self::dict_get_str(dict, "msgtype").unwrap_or_default();
        let sender_id = Self::dict_get_str(dict, "senderStaffId")
            .or_else(|| Self::dict_get_str(dict, "senderId"))
            .or_else(|| Self::dict_get_str(dict, "staffId"));
        let sender_name = Self::dict_get_str(dict, "senderNick");
        let source_msg_id = Self::dict_get_str(dict, "messageId")
            .or_else(|| Self::dict_get_str(dict, "msgId"));

        let mut extra: Vec<(String, String)> = Vec::new();
        for (key, value) in dict.iter() {
            let k: String = match key.extract() {
                Ok(s) => s,
                Err(_) => continue,
            };
            if matches!(
                k.as_str(),
                "text" | "msgtype" | "senderId" | "staffId" | "senderNick" | "messageId" | "msgId"
            ) {
                continue;
            }
            let v: String = value.str().and_then(|s| s.extract()).unwrap_or_default();
            if !v.is_empty() {
                extra.push((k, v));
            }
        }

        Ok(PyParsedEnvelope {
            type_: format!("dingtalk.{}", msgtype),
            msg_kind: if msgtype.is_empty() { "text".to_string() } else { msgtype },
            text,
            source_msg_id,
            sender_id,
            sender_name,
            extra,
        })
    }

    fn parse_json_impl(&self, json_text: &str) -> PyResult<PyParsedEnvelope> {
        let value: Value = serde_json::from_str(json_text)
            .map_err(|e| PyValueError::new_err(format!("JSON 解析失败: {}", e)))?;

        let obj = value
            .as_object()
            .ok_or_else(|| PyValueError::new_err("钉钉消息必须是 JSON 对象"))?;

        let text = obj
            .get("text")
            .and_then(|v| v.get("content"))
            .and_then(|v| v.as_str())
            .map(String::from)
            .unwrap_or_default();

        let msgtype = obj.get("msgtype").and_then(|v| v.as_str()).unwrap_or_default();

        let sender_id = obj
            .get("senderId")
            .and_then(|v| v.as_str())
            .map(String::from)
            .or_else(|| obj.get("staffId").and_then(|v| v.as_str().map(String::from)));

        let sender_name = obj.get("senderNick")
            .and_then(|v| v.as_str())
            .map(String::from);

        let source_msg_id = obj.get("messageId")
            .and_then(|v| v.as_str())
            .map(String::from)
            .or_else(|| obj.get("msgId").and_then(|v| v.as_str().map(String::from)));

        let mut extra: Vec<(String, String)> = Vec::new();
        for (k, v) in obj {
            if matches!(
                k.as_str(),
                "text" | "msgtype" | "senderId" | "staffId" | "senderNick" | "messageId" | "msgId"
            ) {
                continue;
            }
            if let Some(s) = v.as_str() {
                extra.push((k.clone(), s.to_string()));
            }
        }

        Ok(PyParsedEnvelope {
            type_: format!("dingtalk.{}", msgtype),
            msg_kind: if msgtype.is_empty() { "text".to_string() } else { msgtype.to_string() },
            text,
            source_msg_id,
            sender_id,
            sender_name,
            extra,
        })
    }
}

#[pymethods]
impl PyDingtalkMessageParser {
    #[new]
    #[pyo3(signature = (text_keys=None, sender_keys=None))]
    fn py_new(
        text_keys: Option<Vec<String>>,
        sender_keys: Option<Vec<String>>,
    ) -> Self {
        Self {
            text_keys: text_keys.unwrap_or_else(|| vec!["text.content".to_string()]),
            sender_keys: sender_keys.unwrap_or_default(),
        }
    }

    /// 解析钉钉 dict.
    fn parse_dict(&self, raw: &Bound<'_, PyDict>) -> PyResult<PyParsedEnvelope> {
        self.parse_dict_impl(raw)
    }

    /// 解析钉钉 JSON 文本.
    fn parse(&self, json_text: &str) -> PyResult<PyParsedEnvelope> {
        self.parse_json_impl(json_text)
    }
}

/// ERP 消息解析器.
#[pyclass(module = "corecore", name = "ErpMessageParser")]
pub struct PyErpMessageParser {
    type_keys: Vec<String>,
    content_keys: Vec<String>,
}

impl PyErpMessageParser {
    fn parse_json_impl(&self, json_text: &str) -> PyResult<PyParsedEnvelope> {
        let value: Value = serde_json::from_str(json_text)
            .map_err(|e| PyValueError::new_err(format!("JSON 解析失败: {}", e)))?;

        let obj = value
            .as_object()
            .ok_or_else(|| PyValueError::new_err("ERP 消息必须是 JSON 对象"))?;

        // type
        let mut type_ = "erp.unknown".to_string();
        for key in &self.type_keys {
            if let Some(v) = obj.get(key.as_str()) {
                if let Some(s) = v.as_str() {
                    if !s.is_empty() {
                        if s.starts_with("erp.") {
                            type_ = s.to_string();
                        } else {
                            type_ = format!("erp.{}", s);
                        }
                        break;
                    }
                }
            }
        }

        // text
        let mut text = String::new();
        for key in &self.content_keys {
            if let Some(v) = obj.get(key.as_str()) {
                if let Some(s) = v.as_str() {
                    let trimmed = s.trim();
                    if !trimmed.is_empty() {
                        text = trimmed.to_string();
                        break;
                    }
                }
            }
        }

        let source_msg_id = obj.get("id")
            .or_else(|| obj.get("msgId"))
            .or_else(|| obj.get("messageId"))
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .map(String::from);

        let sender_id = obj
            .get("from")
            .or_else(|| obj.get("sender"))
            .or_else(|| obj.get("userId"))
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .map(String::from);

        let sender_name = obj
            .get("fromName")
            .or_else(|| obj.get("senderName"))
            .or_else(|| obj.get("userName"))
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .map(String::from);

        let mut extra: Vec<(String, String)> = Vec::new();
        let skip_keys = [
            "type", "event", "payload", "content", "message", "text",
            "id", "msgId", "messageId", "from", "sender", "userId",
            "fromName", "senderName", "userName",
        ];
        for (k, v) in obj {
            if skip_keys.contains(&k.as_str()) {
                continue;
            }
            if let Some(s) = v.as_str() {
                extra.push((k.clone(), s.to_string()));
            }
        }

        Ok(PyParsedEnvelope {
            type_,
            msg_kind: "erp".to_string(),
            text,
            source_msg_id,
            sender_id,
            sender_name,
            extra,
        })
    }
}

#[pymethods]
impl PyErpMessageParser {
    #[new]
    #[pyo3(signature = (type_keys=None, content_keys=None))]
    fn py_new(
        type_keys: Option<Vec<String>>,
        content_keys: Option<Vec<String>>,
    ) -> Self {
        Self {
            type_keys: type_keys.unwrap_or_else(|| vec!["type".to_string(), "event".to_string()]),
            content_keys: content_keys.unwrap_or_else(|| {
                vec!["content".to_string(), "message".to_string(), "text".to_string()]
            }),
        }
    }

    /// 解析 ERP JSON 文本.
    fn parse(&self, json_text: &str) -> PyResult<PyParsedEnvelope> {
        self.parse_json_impl(json_text)
    }

    /// 解析 ERP dict.
    fn parse_dict(&self, raw: &Bound<'_, PyDict>) -> PyResult<PyParsedEnvelope> {
        // type
        let mut type_ = "erp.unknown".to_string();
        for key in &self.type_keys {
            let v = raw.get_item(key.as_str()).ok().flatten();
            if let Some(v) = v {
                if let Ok(s) = v.extract::<String>() {
                    if !s.is_empty() {
                        // Already prefixed (e.g. "erp.order_status") or raw (e.g. "order_status")
                        if s.starts_with("erp.") {
                            type_ = s;
                        } else {
                            type_ = format!("erp.{}", s);
                        }
                        break;
                    }
                }
            }
        }

        // text
        let mut text = String::new();
        // First try top-level keys
        for key in &self.content_keys {
            let v = raw.get_item(key.as_str()).ok().flatten();
            if let Some(v) = v {
                if let Ok(s) = v.extract::<String>() {
                    let trimmed = s.trim();
                    if !trimmed.is_empty() {
                        text = trimmed.to_string();
                        break;
                    }
                }
            }
        }
        // Then try nested payload.content
        if text.is_empty() {
            if let Some(payload) = raw.get_item("payload").ok().flatten() {
                if let Ok(payload_dict) = payload.cast::<PyDict>() {
                    for key in &self.content_keys {
                        let v = payload_dict.get_item(key.as_str()).ok().flatten();
                        if let Some(v) = v {
                            if let Ok(s) = v.extract::<String>() {
                                let trimmed = s.trim();
                                if !trimmed.is_empty() {
                                    text = trimmed.to_string();
                                    break;
                                }
                            }
                        }
                    }
                }
            }
        }

        let source_msg_id = raw.get_item("id")
            .ok()
            .flatten()
            .and_then(|v| v.extract::<String>().ok())
            .filter(|s| !s.is_empty());

        let sender_id = raw.get_item("from")
            .ok()
            .flatten()
            .or_else(|| raw.get_item("sender").ok().flatten())
            .or_else(|| raw.get_item("userId").ok().flatten())
            .and_then(|v| v.extract::<String>().ok())
            .filter(|s| !s.is_empty());

        let sender_name = raw.get_item("fromName")
            .ok()
            .flatten()
            .or_else(|| raw.get_item("senderName").ok().flatten())
            .or_else(|| raw.get_item("userName").ok().flatten())
            .and_then(|v| v.extract::<String>().ok())
            .filter(|s| !s.is_empty());

        let mut extra: Vec<(String, String)> = Vec::new();
        let skip_keys = [
            "type", "event", "payload", "content", "message", "text",
            "id", "msgId", "messageId", "from", "sender", "userId",
            "fromName", "senderName", "userName",
        ];
        for (k, v) in raw.iter() {
            let k_str: String = match k.extract() {
                Ok(s) => s,
                Err(_) => continue,
            };
            if skip_keys.contains(&k_str.as_str()) {
                continue;
            }
            if let Ok(s) = v.extract::<String>() {
                extra.push((k_str, s));
            }
        }

        Ok(PyParsedEnvelope {
            type_,
            msg_kind: "erp".to_string(),
            text,
            source_msg_id,
            sender_id,
            sender_name,
            extra,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dingtalk_parse() {
        let parser = PyDingtalkMessageParser::py_new(None, None);
        let json = r#"{"msgtype":"text","text":{"content":"hello"},"senderId":"uid123","senderNick":"Alice","messageId":"msg001"}"#;
        let result = parser.parse(json).unwrap();
        assert_eq!(result.type_, "dingtalk.text");
        assert_eq!(result.msg_kind, "text");
        assert_eq!(result.text, "hello");
        assert_eq!(result.sender_id, Some("uid123".to_string()));
        assert_eq!(result.sender_name, Some("Alice".to_string()));
        assert_eq!(result.source_msg_id, Some("msg001".to_string()));
    }

    #[test]
    fn erp_parse() {
        let parser = PyErpMessageParser::py_new(None, None);
        let json = r#"{"type":"order","content":"order #12345 created","from":"erp_sys","id":"evt001"}"#;
        let result = parser.parse(json).unwrap();
        assert_eq!(result.type_, "erp.order");
        assert_eq!(result.msg_kind, "erp");
        assert_eq!(result.text, "order #12345 created");
        assert_eq!(result.sender_id, Some("erp_sys".to_string()));
        assert_eq!(result.source_msg_id, Some("evt001".to_string()));
    }
}
