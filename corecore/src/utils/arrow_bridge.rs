//! corecore Arrow/Polars 桥接工具。
//!
//! 所有需要把数据从 Rust 暴露给 Python 的模块（`db_row_decoder`、`snapshot_io`、
//! `dispatch_parser`）都通过 `pyo3_polars::PyDataFrame` 走零拷贝。本文件集中
//! 收口"构造 Polars DataFrame"和"类型推断"这两件事，避免每个模块重复实现。
//!
//! 注意: 本模块需要 PyO3 0.29 + Polars 0.46 的双重兼容。

use polars::prelude::*;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyAnyMethods;

/// 把 `Vec<Vec<Py<PyAny>>>` 转成列优先的 `Series` 集合。
///
/// 行为约束：
/// - 单列出现 None 时填充 `null`；
/// - 列内类型由 `hint` 决定（外部传入），避免 Rust 端再做类型推断
///   （推断会拿 GIL，多列循环很贵）。
pub fn build_series(
    py: Python<'_>,
    rows: &[Vec<Py<PyAny>>],
    schema: &[SeriesSchema],
) -> PyResult<Vec<Series>> {
    let n_rows = rows.len();
    let mut cols: Vec<Vec<AnyValue<'_>>> = schema
        .iter()
        .map(|_s| Vec::with_capacity(n_rows))
        .collect();

    for row in rows {
        for (i, cell) in row.iter().enumerate() {
            if i >= cols.len() {
                break;
            }
            let bound = cell.bind(py);
            let v = if bound.is_none() {
                AnyValue::Null
            } else {
                py_to_anyvalue(bound, schema[i].kind)?
            };
            cols[i].push(v);
        }
    }

    let mut out = Vec::with_capacity(schema.len());
    for (i, s) in schema.iter().enumerate() {
        let col = std::mem::take(&mut cols[i]);
        let s = series_from_any_values(&s.name, col, s.kind)?;
        out.push(s);
    }
    Ok(out)
}

/// 列定义（name + 期望 dtype）。
pub struct SeriesSchema {
    pub name: String,
    pub kind: DtypeKind,
}

impl SeriesSchema {
    pub fn new(name: impl Into<String>, kind: DtypeKind) -> Self {
        Self {
            name: name.into(),
            kind,
        }
    }
}

/// Python 端 `ColumnSchema.dtype_hint` 字符串映射到 Rust 侧 dtype。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DtypeKind {
    Int64,
    Float64,
    Bool,
    Utf8,
    Datetime,
    /// 自动推断：第一个非 None 值决定。
    Auto,
}

impl DtypeKind {
    pub fn from_hint(hint: &str) -> Self {
        match hint.trim().to_ascii_lowercase().as_str() {
            "int" | "int64" | "i64" | "bigint" | "long" => Self::Int64,
            "float" | "float64" | "f64" | "double" | "numeric" | "decimal" => Self::Float64,
            "bool" | "boolean" => Self::Bool,
            "str" | "string" | "utf8" | "text" | "varchar" => Self::Utf8,
            "datetime" | "timestamp" | "date" => Self::Datetime,
            _ => Self::Auto,
        }
    }
}

/// 把 PyAny 转成 Polars AnyValue（PyO3 0.29 API: extract 不再需要 py 参数）。
fn py_to_anyvalue<'py>(obj: &Bound<'py, PyAny>, kind: DtypeKind) -> PyResult<AnyValue<'py>> {
    match kind {
        DtypeKind::Int64 => {
            if let Ok(v) = obj.extract::<i64>() {
                Ok(AnyValue::Int64(v))
            } else if let Ok(v) = obj.extract::<f64>() {
                Ok(AnyValue::Int64(v as i64))
            } else {
                Ok(AnyValue::Null)
            }
        }
        DtypeKind::Float64 => {
            if let Ok(v) = obj.extract::<f64>() {
                Ok(AnyValue::Float64(v))
            } else if let Ok(v) = obj.extract::<i64>() {
                Ok(AnyValue::Float64(v as f64))
            } else {
                Ok(AnyValue::Null)
            }
        }
        DtypeKind::Bool => {
            if let Ok(v) = obj.extract::<bool>() {
                Ok(AnyValue::Boolean(v))
            } else {
                Ok(AnyValue::Null)
            }
        }
        DtypeKind::Utf8 => {
            if let Ok(v) = obj.extract::<String>() {
                Ok(AnyValue::StringOwned(v.into()))
            } else {
                Ok(AnyValue::Null)
            }
        }
        DtypeKind::Datetime => {
            if let Ok(v) = obj.extract::<i64>() {
                Ok(AnyValue::Datetime(v, TimeUnit::Milliseconds, None))
            } else {
                Ok(AnyValue::Null)
            }
        }
        DtypeKind::Auto => {
            // 优先尝试 int64 → float64 → bool → string
            if let Ok(v) = obj.extract::<i64>() {
                Ok(AnyValue::Int64(v))
            } else if let Ok(v) = obj.extract::<f64>() {
                Ok(AnyValue::Float64(v))
            } else if let Ok(v) = obj.extract::<bool>() {
                Ok(AnyValue::Boolean(v))
            } else if let Ok(v) = obj.extract::<String>() {
                Ok(AnyValue::StringOwned(v.into()))
            } else {
                Ok(AnyValue::Null)
            }
        }
    }
}

/// 列优先 AnyValue 转成 Series。
///
/// Polars 0.46: `from_iter_options` 接受 `PlSmallStr`（`&str` 自动转换仍然支持）。
fn series_from_any_values<'a>(
    name: &str,
    values: Vec<AnyValue<'a>>,
    kind: DtypeKind,
) -> PyResult<Series> {
    let s = match kind {
        DtypeKind::Int64 => {
            let it = values.into_iter().map(|v| match v {
                AnyValue::Int64(n) => Some(n),
                _ => None,
            });
            Int64Chunked::from_iter_options(name.into(), it).into_series()
        }
        DtypeKind::Float64 => {
            let it = values.into_iter().map(|v| match v {
                AnyValue::Float64(n) => Some(n),
                _ => None,
            });
            Float64Chunked::from_iter_options(name.into(), it).into_series()
        }
        DtypeKind::Bool => {
            let it = values.into_iter().map(|v| match v {
                AnyValue::Boolean(b) => Some(b),
                _ => None,
            });
            BooleanChunked::from_iter_options(name.into(), it).into_series()
        }
        DtypeKind::Utf8 => {
            let it = values.into_iter().map(|v| match v {
                AnyValue::StringOwned(s) => Some(s.to_string()),
                _ => None,
            });
            StringChunked::from_iter_options(name.into(), it).into_series()
        }
        DtypeKind::Datetime => {
            let it = values.into_iter().map(|v| match v {
                AnyValue::Datetime(n, _, _) => Some(n),
                _ => None,
            });
            // Polars 0.46: DatetimeChunked 不是 PolarsNumericType,
            // 不能直接调用 from_iter_options。先建 Int64 chunked 再 cast。
            let int_ca = Int64Chunked::from_iter_options(name.into(), it);
            int_ca
                .cast(&DataType::Datetime(TimeUnit::Milliseconds, None))
                .map_err(|e| PyValueError::new_err(format!("datetime cast 失败: {}", e)))?
        }
        DtypeKind::Auto => {
            // Auto 模式已经按 AnyValue 填充；直接构造 Series
            return Err(PyValueError::new_err(
                "DtypeKind::Auto must be expanded before series_from_any_values",
            ));
        }
    };
    Ok(s)
}

/// None/Unit 检查辅助：`_is_none` 用 fast path 判定 None。
#[inline]
pub fn obj_is_none(obj: &Bound<'_, PyAny>) -> bool {
    obj.is_none()
}

/// 朴素 Datetime 列构造（绕过 polars 时间单位限制）。
///
/// Polars 0.46: DatetimeChunked 不再支持 from_iter_options。
/// 先建 Int64 chunked 再 cast 到 Datetime。
pub fn build_datetime_series(name: &str, values: Vec<Option<i64>>) -> Series {
    let int_ca = Int64Chunked::from_iter_options(name.into(), values.into_iter());
    int_ca
        .cast(&DataType::Datetime(TimeUnit::Milliseconds, None))
        .expect("Int64 -> Datetime cast should not fail")
}

/// 朴素字符串列构造。
pub fn build_string_series(name: &str, values: Vec<Option<String>>) -> Series {
    StringChunked::from_iter_options(name.into(), values.into_iter()).into_series()
}

/// 朴素整型列构造。
pub fn build_int_series(name: &str, values: Vec<Option<i64>>) -> Series {
    Int64Chunked::from_iter_options(name.into(), values.into_iter()).into_series()
}

/// 朴素浮点列构造。
pub fn build_float_series(name: &str, values: Vec<Option<f64>>) -> Series {
    Float64Chunked::from_iter_options(name.into(), values.into_iter()).into_series()
}

/// 朴素布尔列构造。
pub fn build_bool_series(name: &str, values: Vec<Option<bool>>) -> Series {
    BooleanChunked::from_iter_options(name.into(), values.into_iter()).into_series()
}

/// 共享一个空的列优先 DataFrame。
///
/// Polars 0.46: `empty_with_schema` 接受 `&Schema`（不再需要 Arc 包装）。
#[allow(dead_code)]
pub fn empty_dataframe() -> DataFrame {
    let schema = Schema::default();
    DataFrame::empty_with_schema(&schema)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dtype_hint_mapping() {
        assert_eq!(DtypeKind::from_hint("int64"), DtypeKind::Int64);
        assert_eq!(DtypeKind::from_hint("BIGINT"), DtypeKind::Int64);
        assert_eq!(DtypeKind::from_hint("float64"), DtypeKind::Float64);
        assert_eq!(DtypeKind::from_hint("text"), DtypeKind::Utf8);
        assert_eq!(DtypeKind::from_hint("datetime"), DtypeKind::Datetime);
        assert_eq!(DtypeKind::from_hint("xxx"), DtypeKind::Auto);
    }

    #[test]
    fn build_int_series_basic() {
        let s = build_int_series("x", vec![Some(1), None, Some(3)]);
        assert_eq!(s.len(), 3);
        assert_eq!(s.null_count(), 1);
    }

    #[test]
    fn build_string_series_basic() {
        let s = build_string_series("x", vec![Some("a".into()), None]);
        assert_eq!(s.len(), 2);
    }
}