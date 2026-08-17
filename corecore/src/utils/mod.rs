//! corecore 工具模块

pub mod lru;
pub mod time;

/// 快速 ASCII lowercase 转换
/// 对于纯 ASCII 文本，比 std 的 to_lowercase 快 3-5x
#[inline]
pub fn fast_ascii_lowercase(input: &str) -> String {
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
