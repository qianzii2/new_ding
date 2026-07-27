//! FlatBuffers 序列化模块 - 为 PyEnvelope 提供高性能二进制序列化.
//!
//! 与 JSON 相比，FlatBuffers 具有以下优势：
//! - 无需解析即可直接访问字段（zero-copy）
//! - 反序列化速度比 JSON 快 10-50x
//! - 序列化后的数据可以内存映射访问
//!
//! 使用方式：
//! ```python
//! from corecore import flatbuffers_serde
//!
//! # 序列化
//! data = flatbuffers_serde.envelope_to_bytes(envelope)
//!
//! # 反序列化
//! envelope = flatbuffers_serde.bytes_to_envelope(data)
//! ```

use std::collections::HashMap;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;

use crate::envelope::PyEnvelope;

#[cfg(feature = "flatbuffers")]
mod fb_impl {
    use super::*;
    use flatbuffers::{FlatBufferBuilder, WIPOffset};

    /// 将 PyEnvelope 序列化为 FlatBuffers 二进制格式.
    #[pyfunction]
    pub fn envelope_to_bytes(env: &PyEnvelope) -> PyResult<Vec<u8>> {
        let mut builder = FlatBufferBuilder::new();

        // 创建字符串字段
        let id = builder.create_string(&env.id);
        let type_ = builder.create_string(&env.type_);
        let source_kind = builder.create_string(env.source_kind.as_deref().unwrap_or(""));
        let source_name = builder.create_string(env.source_name.as_deref().unwrap_or(""));
        let msg_kind = builder.create_string(&env.msg_kind);
        let text = builder.create_string(&env.text);

        // content 字段: 扁平化为 key/value 交错数组
        let content_keys: Vec<_> = env.content.keys().map(|s| builder.create_string(s)).collect();
        let content_vals: Vec<_> = env.content.values().map(|s| builder.create_string(s)).collect();
        let content_kv = builder.create_vector(&content_keys);
        let content_vv = builder.create_vector(&content_vals);

        // raw 字段
        let raw_keys: Vec<_> = env.raw.keys().map(|s| builder.create_string(s)).collect();
        let raw_vals: Vec<_> = env.raw.values().map(|s| builder.create_string(s)).collect();
        let raw_kv = builder.create_vector(&raw_keys);
        let raw_vv = builder.create_vector(&raw_vals);

        // 可选字符串字段
        let source_msg_id = builder.create_string(env.source_msg_id.as_deref().unwrap_or(""));
        let conversation_id = builder.create_string(env.conversation_id.as_deref().unwrap_or(""));
        let sender_id = builder.create_string(env.sender_id.as_deref().unwrap_or(""));
        let sender_name = builder.create_string(env.sender_name.as_deref().unwrap_or(""));
        let reply_to_kind = builder.create_string(env.reply_to_kind.as_deref().unwrap_or(""));
        let reply_to_name = builder.create_string(env.reply_to_name.as_deref().unwrap_or(""));
        let trace_id = builder.create_string(&env.trace_id);
        let upstream_trace_id = builder.create_string(env.upstream_trace_id.as_deref().unwrap_or(""));
        let topic = builder.create_string(env.topic.as_deref().unwrap_or(""));

        // 构建 Envelope
        let mut fb_env = newding::fb::EnvelopeBuilder::new(&mut builder);
        fb_env.add_id(id);
        fb_env.add_type_(type_);
        fb_env.add_source_kind(source_kind);
        fb_env.add_source_name(source_name);
        fb_env.add_msg_kind(msg_kind);
        fb_env.add_text(text);
        fb_env.add_content(content_kv);
        fb_env.add_content(content_vv);
        fb_env.add_raw(raw_kv);
        fb_env.add_raw(raw_vv);
        fb_env.add_source_msg_id(source_msg_id);
        fb_env.add_conversation_id(conversation_id);
        fb_env.add_sender_id(sender_id);
        fb_env.add_sender_name(sender_name);
        fb_env.add_reply_to_kind(reply_to_kind);
        fb_env.add_reply_to_name(reply_to_name);
        fb_env.add_trace_id(trace_id);
        fb_env.add_upstream_trace_id(upstream_trace_id);
        fb_env.add_hop_count(env.hop_count);
        fb_env.add_topic(topic);
        fb_env.add_received_at(env.received_at);

        let env_offset = fb_env.finish();

        builder.finish(env_offset);

        Ok(builder.finished_data().to_vec())
    }

    /// 从 FlatBuffers 二进制格式反序列化为 PyEnvelope.
    #[pyfunction]
    pub fn bytes_to_envelope(data: &[u8]) -> PyResult<PyEnvelope> {
        let buf = flatbuffers::get_root::<flatbuffers::Verifiable>(data)
            .map_err(|e| PyValueError::new_err(format!("无效的 FlatBuffers 数据: {e}")))?;

        // 读取字段
        let id = buf.id().map(|s| s.to_string()).unwrap_or_default();
        let type_ = buf.type_().map(|s| s.to_string()).unwrap_or_default();
        let source_kind = buf.source_kind().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let source_name = buf.source_name().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let msg_kind = buf.msg_kind().map(|s| s.to_string()).unwrap_or_else(|| "unknown".to_string());
        let text = buf.text().map(|s| s.to_string()).unwrap_or_default();

        // content: 交错数组
        let mut content = HashMap::new();
        let c_keys = buf.content();
        // 注意: FlatBuffers struct 数组需要特殊处理，这里简化处理
        // 实际实现中需要根据具体 schema 调整
        if let Some(keys) = c_keys {
            // content 是 string 数组，格式为 key1, val1, key2, val2, ...
            let len = keys.len();
            if len % 2 == 0 {
                for i in (0..len).step_by(2) {
                    if let (Some(k), Some(v)) = (keys.get(i), keys.get(i + 1)) {
                        content.insert(k.to_string(), v.to_string());
                    }
                }
            }
        }

        // raw 字段
        let mut raw = HashMap::new();
        if let Some(r_keys) = buf.raw() {
            let len = r_keys.len();
            if len % 2 == 0 {
                for i in (0..len).step_by(2) {
                    if let (Some(k), Some(v)) = (r_keys.get(i), r_keys.get(i + 1)) {
                        raw.insert(k.to_string(), v.to_string());
                    }
                }
            }
        }

        let source_msg_id = buf.source_msg_id().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let conversation_id = buf.conversation_id().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let sender_id = buf.sender_id().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let sender_name = buf.sender_name().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let reply_to_kind = buf.reply_to_kind().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let reply_to_name = buf.reply_to_name().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let trace_id = buf.trace_id().map(|s| s.to_string()).unwrap_or_default();
        let upstream_trace_id = buf.upstream_trace_id().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let hop_count = buf.hop_count();
        let topic = buf.topic().map(|s| s.to_string()).filter(|s| !s.is_empty());
        let received_at = buf.received_at();

        Ok(PyEnvelope {
            id,
            type_,
            source_kind,
            source_name,
            msg_kind,
            text,
            content,
            raw,
            source_msg_id,
            conversation_id,
            sender_id,
            sender_name,
            reply_to_kind,
            reply_to_name,
            trace_id,
            upstream_trace_id,
            hop_count,
            topic,
            received_at,
        })
    }
}

#[cfg(not(feature = "flatbuffers"))]
mod fb_impl {
    use super::*;

    /// 当 flatbuffers feature 未启用时返回错误.
    #[pyfunction]
    pub fn envelope_to_bytes(_env: &PyEnvelope) -> PyResult<Vec<u8>> {
        Err(PyRuntimeError::new_err(
            "FlatBuffers 未启用。请在 Cargo.toml 中启用 flatbuffers feature: default = [\"flatbuffers\"]",
        ))
    }

    /// 当 flatbuffers feature 未启用时返回错误.
    #[pyfunction]
    pub fn bytes_to_envelope(_data: &[u8]) -> PyResult<PyEnvelope> {
        Err(PyRuntimeError::new_err(
            "FlatBuffers 未启用。请在 Cargo.toml 中启用 flatbuffers feature: default = [\"flatbuffers\"]",
        ))
    }
}

pub use fb_impl::*;
