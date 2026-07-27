"""Comprehensive benchmark with more iterations"""
import time
import gc
import statistics
from corecore import RuleEngine, IdempotencyStore, SlidingWindowRateLimiter, Envelope


def measure(name, func, n=100, warmup=20):
    """测量函数性能"""
    for _ in range(warmup):
        func()

    times = []
    for _ in range(n):
        t0 = time.perf_counter()
        func()
        times.append((time.perf_counter() - t0) * 1000)

    return {
        "name": name,
        "mean": statistics.mean(times),
        "stdev": statistics.stdev(times) if len(times) > 1 else 0,
        "min": min(times),
        "max": max(times),
        "ops": 1000 / statistics.mean(times),
    }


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


def bench_envelope_simple():
    """Envelope 简单序列化"""
    def run():
        env = Envelope(
            id="bench",
            type_="dingtalk.message",
            source_kind="dingtalk",
            source_name="bot1",
            msg_kind="text",
            text="这是一条测试消息",
        )
        env.to_json()
    return run


def bench_envelope_parse():
    """Envelope JSON 解析"""
    json_str = '{"id":"test","type_":"dingtalk.message","msg_kind":"text","text":"hello"}'
    def run():
        Envelope.from_json(json_str)
    return run


def print_result(r):
    print(f"  {r['name']:30s}: {r['mean']:8.4f} ms  (stdev={r['stdev']:7.4f})  [{r['ops']:12.0f} ops/s]")


if __name__ == "__main__":
    gc.disable()

    print("=" * 70)
    print("Comprehensive Corecore Benchmarks (n=100, warmup=20)")
    print("=" * 70)

    results = []

    print("\nRuleEngine:")
    r = measure("RuleEngine batch (1000)", bench_rule_engine())
    results.append(r)
    print_result(r)

    print("\nIdempotency:")
    r = measure("Idempotency batch (1000)", bench_idempotency())
    results.append(r)
    print_result(r)

    print("\nSlidingWindow RateLimiter:")
    r = measure("RateLimiter batch (1000)", bench_rate_limiter())
    results.append(r)
    print_result(r)

    print("\nEnvelope:")
    r = measure("Envelope serialize (100)", bench_envelope())
    results.append(r)
    print_result(r)

    r = measure("Envelope simple", bench_envelope_simple())
    results.append(r)
    print_result(r)

    r = measure("Envelope from_json", bench_envelope_parse())
    results.append(r)
    print_result(r)

    print("\n" + "=" * 70)
    print("Summary:")
    print("=" * 70)
    for r in results:
        print(f"  {r['name']:30s}: {r['mean']:.4f} ms")

    gc.enable()
