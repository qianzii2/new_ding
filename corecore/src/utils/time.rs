//! corecore 时间工具。
//!
//! 墙钟 (`SystemTime`) 受 NTP 等外部源影响，会回拨或跳变，因此不应用于 TTL
//! 与熔断恢复窗口。本文件统一通过 `std::time::Instant`（单调时钟）计算
//! 跨进程的时间差。`monotonic_secs()` 返回的是"自进程启动至今"的秒数，
//! 切勿与 Unix 时间戳混用。

use std::time::Instant;

/// 进程级单调时钟起点。第一次调用时记录起始点。
static EPOCH: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();

#[inline]
pub fn monotonic_secs() -> f64 {
    let origin = EPOCH.get_or_init(Instant::now);
    origin.elapsed().as_secs_f64()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn monotonic_only_drift_upwards() {
        let a = monotonic_secs();
        std::thread::sleep(std::time::Duration::from_millis(5));
        let b = monotonic_secs();
        assert!(b >= a, "monotonic_secs must be non-decreasing");
    }
}
