"""快速基准测试脚本"""
import time
import gc
import statistics
from corecore import RuleEngine, IdempotencyStore, SlidingWindowRateLimiter, Envelope


def measure(name, func, n=50, warmup=10):
    """测量函数性能"""
    for _ in range(warmup):
        func()

    times = []
    for _ in range(n):
        t0 = time.perf_counter()
        func()
        times.append((time.perf_counter() - t0) * 1000)

    mean_ms = statistics.mean(times)
    stdev = statistics.stdev(times) if len(times) > 1 else 0
    ops = 1000 / mean_ms * n
    print(f"{name}: mean={mean_ms:.4f}ms stdev={stdev:.4f}ms ops/s={ops:.0f}")
    return mean_ms


def bench_rule_engine():
    """RuleEngine 批量匹配"""
    def run():
        engine = RuleEngine(cache_capacity=50000)
        engine.add_keyword_rule(["订单", "取消", "查询", "退款"], case_sensitive=False)
        engine.add_keyword_rule(["紧急", "重要", "优先"], case_sensitive=False)
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_regex_rule(r"refund-\d+")
        engine.add_type_rule("dingtalk.*")
        engine.add_type_rule("erp.**")
        engine.add_msg_kind_rule(["text", "image"])
        texts = [f"测试消息{i}取消订单{i}" for i in range(1000)]
        types = ["dingtalk.message"] * 1000
        engine.match_batch(texts, types)
    return run


def bench_idempotency():
    """IdempotencyStore 批量"""
    def run():
        store = IdempotencyStore(max_size=50000, ttl_seconds=3600)
        keys = [f"k{i}" for i in range(1000)]
        res = store.claim_batch(keys)
        for key, claimed, gen in res:
            if claimed:
                store.complete(key, gen)
    return run


def bench_rate_limiter():
    """SlidingWindow RateLimiter 批量"""
    def run():
        limiter = SlidingWindowRateLimiter(max_per_window=10000, window_seconds=60.0)
        requests = [("dingtalk", f"user{i}") for i in range(1000)]
        limiter.check_batch(requests)
    return run


def bench_envelope():
    """Envelope 序列化"""
    def run():
        env = Envelope(
            id="bench",
            type_="dingtalk.message",
            source_kind="dingtalk",
            source_name="bot1",
            msg_kind="text",
            text="这是一条测试消息",
        )
        for _ in range(100):
            env.to_json()
            Envelope.from_json(env.to_json())
    return run


if __name__ == "__main__":
    gc.disable()
    print("=" * 60)
    print("Baseline Benchmarks")
    print("=" * 60)

    results = {}
    results["rule_engine"] = measure("RuleEngine batch (1000)", bench_rule_engine())
    results["idempotency"] = measure("Idempotency batch (1000)", bench_idempotency())
    results["rate_limiter"] = measure("RateLimiter batch (1000)", bench_rate_limiter())
    results["envelope"] = measure("Envelope serialize (100)", bench_envelope())

    print()
    print("Summary:")
    for name, ms in results.items():
        print(f"  {name:20s}: {ms:.4f} ms")

    gc.enable()
