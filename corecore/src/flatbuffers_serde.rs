//! FlatBuffers 序列化模块 - 为 Envelope 提供高性能二进制序列化.
//!
//! ## FlatBuffers vs JSON
//!
//! FlatBuffers 对比 JSON 的核心优势:
//! - **zero-copy**: 无需解析即可直接访问字段（flatbuffers crate 的 `root()` 返回引用）
//! - **反序列化速度**: 比 JSON 快 10-50x（仅验证偏移量，不复制数据）
//! - **内存映射访问**: 序列化后的数据可以 mmap 访问，适用于消息队列
//!
//! ## 字段映射说明
//!
//! FlatBuffers 原生不支持 nullable 标量字段，通过以下方式处理:
//! - `Option<String>` → 空字符串 `""` 表示 None
//! - 反序列化时检查空字符串，返回 Rust `Option<String>` 的 `None`
//!
//! ## 启用步骤
//!
//! 1. 安装 flatc 编译器:
//!    - macOS: `brew install flatbuffers`
//!    - Linux: `apt install flatbuffers` 或从源码编译
//!    - Windows: 从 https://github.com/google/flatbuffers/releases 下载
//!
//! 2. 构建时启用 feature:
//!    ```bash
//!    cargo build --features flatbuffers
//!    ```
//!
//! ## Python 使用方式
//!
//! ```python
//! from corepkg.contracts.envelope_corecore import FlatBuffersSerializer, Envelope
//!
//! # 检测是否可用
//! if FlatBuffersSerializer.available:
//!     # 序列化
//!     data = FlatBuffersSerializer.dumps(envelope)
//!     # 反序列化
//!     env = FlatBuffersSerializer.loads(data)
//! else:
//!     print("FlatBuffers 未启用，使用 JSON fallback")
//! ```

use pyo3::prelude::*;

use crate::envelope::PyEnvelope;

// 根据 feature 条件编译
#[cfg(feature = "flatbuffers")]
mod fb_impl {
    use super::*;
    use flatbuffers::FlatBufferBuilder;

    // 包含生成代码 (顶级 newding::fb::Envelope 等)
    include!(concat!(env!("OUT_DIR"), "/envelope_generated.rs"));

    // 生成代码在顶级 newding::fb 模块下
    use newding::fb::Envelope;
    use newding::fb::EnvelopeBuilder;

    pub fn envelope_to_bytes_impl(env: &PyEnvelope) -> PyResult<Vec<u8>> {
        let mut builder = FlatBufferBuilder::new();

        let id = builder.create_string(&env.id);
        let type_ = builder.create_string(&env.type_);
        let source_kind = builder.create_string(env.source_kind.as_deref().unwrap_or(""));
        let source_name = builder.create_string(env.source_name.as_deref().unwrap_or(""));
        let msg_kind = builder.create_string(&env.msg_kind);
        let text = builder.create_string(&env.text);

        let content_keys: Vec<_> = env.content.keys().map(|s| builder.create_string(s)).collect();
        let content_vals: Vec<_> = env.content.values().map(|s| builder.create_string(s)).collect();
        let content_keys_vec = builder.create_vector(&content_keys);
        let content_vals_vec = builder.create_vector(&content_vals);

        let raw_keys: Vec<_> = env.raw.keys().map(|s| builder.create_string(s)).collect();
        let raw_vals: Vec<_> = env.raw.values().map(|s| builder.create_string(s)).collect();
        let raw_keys_vec = builder.create_vector(&raw_keys);
        let raw_vals_vec = builder.create_vector(&raw_vals);

        let source_msg_id = builder.create_string(env.source_msg_id.as_deref().unwrap_or(""));
        let conversation_id = builder.create_string(env.conversation_id.as_deref().unwrap_or(""));
        let sender_id = builder.create_string(env.sender_id.as_deref().unwrap_or(""));
        let sender_name = builder.create_string(env.sender_name.as_deref().unwrap_or(""));
        let reply_to_kind = builder.create_string(env.reply_to_kind.as_deref().unwrap_or(""));
        let reply_to_name = builder.create_string(env.reply_to_name.as_deref().unwrap_or(""));
        let trace_id = builder.create_string(&env.trace_id);
        let upstream_trace_id = builder.create_string(env.upstream_trace_id.as_deref().unwrap_or(""));
        let topic = builder.create_string(env.topic.as_deref().unwrap_or(""));

        let mut fb_env = EnvelopeBuilder::new(&mut builder);
        fb_env.add_id(id);
        fb_env.add_type_(type_);
        fb_env.add_source_kind(source_kind);
        fb_env.add_source_name(source_name);
        fb_env.add_msg_kind(msg_kind);
        fb_env.add_text(text);
        fb_env.add_content_keys(content_keys_vec);
        fb_env.add_content_vals(content_vals_vec);
        fb_env.add_raw_keys(raw_keys_vec);
        fb_env.add_raw_vals(raw_vals_vec);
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
        builder.finish(env_offset, None);

        Ok(builder.finished_data().to_vec())
    }

    pub fn bytes_to_envelope_impl(data: &[u8]) -> PyResult<PyEnvelope> {
        use std::collections::HashMap;
        use pyo3::exceptions::PyValueError;

        let buf = flatbuffers::root::<Envelope>(data)
            .map_err(|e| PyValueError::new_err(format!("无效的 FlatBuffers 数据: {e}")))?;

        let id = buf.id().map(|s| s.to_string()).unwrap_or_default();
        let type_ = buf.type_().map(|s| s.to_string()).unwrap_or_default();
        let msg_kind = buf.msg_kind().to_string();
        let text = buf.text().to_string();

        let source_kind = if buf.source_kind().is_empty() {
            None
        } else {
            Some(buf.source_kind().to_string())
        };
        let source_name = if buf.source_name().is_empty() {
            None
        } else {
            Some(buf.source_name().to_string())
        };
        let trace_id = buf.trace_id().to_string();
        let hop_count = buf.hop_count();
        let received_at = buf.received_at();
        let topic = if buf.topic().is_empty() {
            None
        } else {
            Some(buf.topic().to_string())
        };

        let mut content = HashMap::new();
        if let (Some(keys), Some(vals)) = (buf.content_keys(), buf.content_vals()) {
            for i in 0..keys.len().min(vals.len()) {
                content.insert(keys.get(i).to_string(), vals.get(i).to_string());
            }
        }

        let mut raw = HashMap::new();
        if let (Some(keys), Some(vals)) = (buf.raw_keys(), buf.raw_vals()) {
            for i in 0..keys.len().min(vals.len()) {
                raw.insert(keys.get(i).to_string(), vals.get(i).to_string());
            }
        }

        let source_msg_id = if buf.source_msg_id().is_empty() {
            None
        } else {
            Some(buf.source_msg_id().to_string())
        };
        let conversation_id = if buf.conversation_id().is_empty() {
            None
        } else {
            Some(buf.conversation_id().to_string())
        };
        let sender_id = if buf.sender_id().is_empty() {
            None
        } else {
            Some(buf.sender_id().to_string())
        };
        let sender_name = if buf.sender_name().is_empty() {
            None
        } else {
            Some(buf.sender_name().to_string())
        };
        let reply_to_kind = if buf.reply_to_kind().is_empty() {
            None
        } else {
            Some(buf.reply_to_kind().to_string())
        };
        let reply_to_name = if buf.reply_to_name().is_empty() {
            None
        } else {
            Some(buf.reply_to_name().to_string())
        };
        let upstream_trace_id = if buf.upstream_trace_id().is_empty() {
            None
        } else {
            Some(buf.upstream_trace_id().to_string())
        };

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
    use pyo3::exceptions::PyRuntimeError;

    pub fn envelope_to_bytes_impl(_env: &PyEnvelope) -> PyResult<Vec<u8>> {
        Err(PyRuntimeError::new_err(
            "FlatBuffers 未启用。请在 corecore/Cargo.toml 中启用 flatbuffers feature \
             并安装 flatc (brew install flatbuffers)",
        ))
    }

    pub fn bytes_to_envelope_impl(_data: &[u8]) -> PyResult<PyEnvelope> {
        Err(PyRuntimeError::new_err(
            "FlatBuffers 未启用。请在 corecore/Cargo.toml 中启用 flatbuffers feature \
             并安装 flatc (brew install flatbuffers)",
        ))
    }
}

// 导出函数（总是可用）
#[pyfunction]
pub fn envelope_to_bytes(env: &PyEnvelope) -> PyResult<Vec<u8>> {
    fb_impl::envelope_to_bytes_impl(env)
}

#[pyfunction]
pub fn bytes_to_envelope(data: &[u8]) -> PyResult<PyEnvelope> {
    fb_impl::bytes_to_envelope_impl(data)
}

// ============ 批量处理函数 ============

/// 批量序列化 - 一次 FFI 调用序列化多个 Envelope
///
/// 这解决了 Python-Rust FFI 开销问题：
/// - 单次调用: FFI 开销 ~5us
/// - 批量 N 次: FFI 开销固定 ~5us，分摊后 ~5us/N
///
/// Args:
///     envs: PyEnvelope 列表
///
/// Returns:
///     Vec<Vec<u8>> - 每个 Envelope 对应的二进制数据
#[pyfunction]
pub fn envelopes_to_bytes(envs: Vec<PyEnvelope>) -> PyResult<Vec<Vec<u8>>> {
    envs.into_iter()
        .map(|env| fb_impl::envelope_to_bytes_impl(&env))
        .collect()
}

/// 批量反序列化 - 一次 FFI 调用反序列化多个二进制数据
///
/// Args:
///     data_list: 二进制数据列表
///
/// Returns:
///     Vec<PyEnvelope> - 反序列化后的 Envelope 列表
#[pyfunction]
pub fn bytes_to_envelopes(data_list: Vec<Vec<u8>>) -> PyResult<Vec<PyEnvelope>> {
    data_list.into_iter().map(|d| fb_impl::bytes_to_envelope_impl(&d)).collect()
}
