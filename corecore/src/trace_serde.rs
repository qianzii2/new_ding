//! Trace Serialization & Writer.

use std::fs::OpenOptions;
use std::io::{BufWriter, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};

use parking_lot::RwLock;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList};

/// 把 PyAny 转成 serde_json::Value (PyO3 0.29 API).
fn pyobj_to_json(obj: &Bound<'_, PyAny>) -> PyResult<serde_json::Value> {
    if obj.is_none() {
        return Ok(serde_json::Value::Null);
    }
    if let Ok(b) = obj.cast::<pyo3::types::PyBool>() {
        return Ok(serde_json::Value::Bool(b.is_true()));
    }
    if let Ok(i) = obj.cast::<pyo3::types::PyInt>() {
        if let Ok(v) = i.extract::<i64>() {
            return Ok(serde_json::Value::Number(v.into()));
        }
    }
    if let Ok(f) = obj.cast::<pyo3::types::PyFloat>() {
        let v: f64 = f.extract().unwrap_or(0.0);
        return Ok(
            serde_json::Number::from_f64(v)
                .map(serde_json::Value::Number)
                .unwrap_or(serde_json::Value::Null),
        );
    }
    if let Ok(s) = obj.cast::<pyo3::types::PyString>() {
        let v: String = s.extract().unwrap_or_default();
        return Ok(serde_json::Value::String(v));
    }
    if let Ok(list) = obj.cast::<PyList>() {
        let items: Result<Vec<serde_json::Value>, _> = list
            .iter()
            .map(|item| pyobj_to_json(&item))
            .collect();
        return Ok(serde_json::Value::Array(items?));
    }
    if let Ok(dict) = obj.cast::<PyDict>() {
        let mut map = serde_json::Map::new();
        for (key, value) in dict.iter() {
            let k: String = key.extract().map_err(|_| {
                PyValueError::new_err("dict key 必须是 str")
            })?;
            let v = pyobj_to_json(&value)?;
            map.insert(k, v);
        }
        return Ok(serde_json::Value::Object(map));
    }
    let s: String = obj.str().and_then(|s| s.extract()).unwrap_or_default();
    Ok(serde_json::Value::String(s))
}

/// Intent 列表 -> JSON bytes.
#[pyfunction]
pub fn encode_intents(intents: &Bound<'_, PyList>) -> PyResult<Vec<u8>> {
    let mut items: Vec<serde_json::Value> = Vec::with_capacity(intents.len());
    for item in intents.iter() {
        let dict = item
            .cast::<PyDict>()
            .map_err(|_| PyValueError::new_err("Intent 必须是 dict"))?;
        let mut map = serde_json::Map::new();
        for (key, value) in dict.iter() {
            let k: String = key.extract().map_err(|_| {
                PyValueError::new_err("dict key 必须是 str")
            })?;
            let v = pyobj_to_json(&value)?;
            map.insert(k, v);
        }
        items.push(serde_json::Value::Object(map));
    }
    serde_json::to_vec(&items)
        .map_err(|e| PyValueError::new_err(format!("JSON 序列化失败: {}", e)))
}

/// SendResult -> JSON bytes.
#[pyfunction]
pub fn encode_send_result(
    succeeded: usize,
    failed: usize,
    errors: &Bound<'_, PyDict>,
    deliveries: &Bound<'_, PyList>,
) -> PyResult<Vec<u8>> {
    let mut map = serde_json::Map::new();
    map.insert("succeeded".to_string(), serde_json::json!(succeeded));
    map.insert("failed".to_string(), serde_json::json!(failed));

    let mut err_map = serde_json::Map::new();
    for (key, value) in errors.iter() {
        let k: String = key.extract().unwrap_or_default();
        let v: String = value.str().and_then(|s| s.extract()).unwrap_or_default();
        err_map.insert(k, serde_json::Value::String(v));
    }
    map.insert("errors".to_string(), serde_json::Value::Object(err_map));

    let mut deliv_list: Vec<serde_json::Value> = Vec::with_capacity(deliveries.len());
    for item in deliveries.iter() {
        let dict = item.cast::<PyDict>()
            .map_err(|_| PyValueError::new_err("delivery 必须是 dict"))?;
        let mut dmap = serde_json::Map::new();
        for (key, value) in dict.iter() {
            let k: String = key.extract().unwrap_or_default();
            let v = pyobj_to_json(&value)?;
            dmap.insert(k, v);
        }
        deliv_list.push(serde_json::Value::Object(dmap));
    }
    map.insert("deliveries".to_string(), serde_json::Value::Array(deliv_list));

    serde_json::to_vec(&map)
        .map_err(|e| PyValueError::new_err(format!("JSON 序列化失败: {}", e)))
}

/// Trace 文件写入器.
#[pyclass(module = "corecore", name = "TraceWriter")]
pub struct PyTraceWriter {
    root: PathBuf,
    inner: RwLock<Option<BufWriter<std::fs::File>>>,
    bytes_written: AtomicU64,
    records_written: AtomicU64,
    flush_every: u64,
}

impl PyTraceWriter {
    fn ensure_open(&self) -> PyResult<()> {
        let mut guard = self.inner.write();
        if guard.is_some() {
            return Ok(());
        }
        std::fs::create_dir_all(&self.root).map_err(|e| {
            PyValueError::new_err(format!(
                "无法创建 trace 目录 {}: {}",
                self.root.display(),
                e
            ))
        })?;
        let path = self.root.join(format!("trace_{}.jsonl", chrono_now_str()));
        let file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&path)
            .map_err(|e| {
                PyValueError::new_err(format!("无法打开 trace 文件 {}: {}", path.display(), e))
            })?;
        *guard = Some(BufWriter::with_capacity(65536, file));
        Ok(())
    }
}

fn chrono_now_str() -> String {
    use std::time::SystemTime;
    let d = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .unwrap_or_default();
    format!("{}", d.as_secs())
}

#[pymethods]
impl PyTraceWriter {
    #[new]
    #[pyo3(signature = (root, flush_every=None))]
    fn py_new(root: String, flush_every: Option<u64>) -> PyResult<Self> {
        let path = PathBuf::from(&root);
        if path.exists() && !path.is_dir() {
            return Err(PyValueError::new_err(format!(
                "trace root {} 存在但不是目录",
                root
            )));
        }
        let flush_every = flush_every.unwrap_or(1000);
        if flush_every == 0 {
            // flush_every=0 会在 write() 的 `count % flush_every` 处除零 panic。
            return Err(PyValueError::new_err("flush_every 必须 > 0"));
        }
        Ok(Self {
            root: path,
            inner: RwLock::new(None),
            bytes_written: AtomicU64::new(0),
            records_written: AtomicU64::new(0),
            flush_every,
        })
    }

    fn write(&self, tid: &str, eid: &str, payload: &Bound<'_, PyAny>) -> PyResult<()> {
        self.ensure_open()?;

        // Handle list[int] (from encode_intents Vec<u8> conversion) or bytes
        let payload_bytes: Vec<u8> = if let Ok(list) = payload.cast::<PyList>() {
            list.iter()
                .map(|item| {
                    let v: u8 = item.extract().map_err(|_| {
                        PyValueError::new_err("payload list must contain bytes (0-255)")
                    })?;
                    Ok(v)
                })
                .collect::<PyResult<Vec<u8>>>()?
        } else if let Ok(bytes_obj) = payload.cast::<PyBytes>() {
            bytes_obj.as_bytes().to_vec()
        } else {
            return Err(PyValueError::new_err(
                "payload must be bytes or list[int]",
            ));
        };

        let base: serde_json::Value =
            match serde_json::from_slice::<serde_json::Value>(&payload_bytes) {
                Ok(v) => serde_json::json!({
                    "tid": tid,
                    "eid": eid,
                    "data": v,
                }),
                Err(_) => serde_json::json!({
                    "tid": tid,
                    "eid": eid,
                    "data": String::from_utf8_lossy(&payload_bytes),
                }),
            };

        let record = serde_json::to_string(&base)
            .map_err(|e| PyValueError::new_err(format!("JSON 序列化失败: {}", e)))?;

        let mut guard = self.inner.write();
        if let Some(ref mut writer) = *guard {
            writer
                .write_all(record.as_bytes())
                .map_err(|e| PyValueError::new_err(format!("写入失败: {}", e)))?;
            writer
                .write_all(b"\n")
                .map_err(|e| PyValueError::new_err(format!("写入失败: {}", e)))?;

            self.bytes_written.fetch_add(record.len() as u64, Ordering::Relaxed);
            // 直接用 records_written 同时承担"已写记录计数"与 flush 节流判断，
            // 曾另设 record_count 字段但从不递增 records_written，导致其恒为 0。
            let count = self.records_written.fetch_add(1, Ordering::Relaxed) + 1;
            if count % self.flush_every == 0 {
                writer.flush().map_err(|e| {
                    PyValueError::new_err(format!("flush 失败: {}", e))
                })?;
            }
        }
        Ok(())
    }

    fn flush(&self) -> PyResult<()> {
        let mut guard = self.inner.write();
        if let Some(ref mut writer) = *guard {
            writer.flush().map_err(|e| PyValueError::new_err(format!("flush 失败: {}", e)))?;
        }
        Ok(())
    }

    fn bytes_written(&self) -> u64 {
        self.bytes_written.load(Ordering::Relaxed)
    }

    fn records_written(&self) -> u64 {
        self.records_written.load(Ordering::Relaxed)
    }

    fn close(&self) -> PyResult<()> {
        let mut guard = self.inner.write();
        if let Some(mut writer) = guard.take() {
            writer.flush().map_err(|e| PyValueError::new_err(format!("close flush 失败: {}", e)))?;
        }
        Ok(())
    }
}

impl Drop for PyTraceWriter {
    fn drop(&mut self) {
        let mut guard = self.inner.write();
        if let Some(mut writer) = guard.take() {
            let _ = writer.flush();
        }
    }
}
