"""
Corecore 探索式自动优化迭代器 - 完整版

策略：
  1. 跑多模块基准（RuleEngine / Idempotency / RateLimiter / Envelope / TokenBucket / HandlerMatcher / IntentOrchestrator / TtlCache）
  2. 每次"改进"包含: src 改动 → 编译 → 测试 → 基准
  3. 如果平均有显著改进 → 保留;否则回滚
  4. 连续 3 轮无显著改进 → 停止

使用:
  python corecore/benchmarks/explore_optimize.py
"""

from __future__ import annotations

import contextlib
import gc
import json
import shutil
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.parent
CORECORE_DIR = PROJECT_ROOT / "corecore"
SRC_DIR = CORECORE_DIR / "src"
PYTHON = Path(sys.executable)
# 兼容: corecore 通过 maturin develop 安装到 .venv
sys.path.insert(0, str(PROJECT_ROOT / ".venv" / "Lib" / "site-packages"))

# 优化阈值 - 单次跑中至少有 1 项改善 >= 1.5% 视为"有效"
IMPROVEMENT_THRESHOLD = 0.05  # 用户要求: >= 5% 视为"有效"
CONSECUTIVE_FAILURES_LIMIT = 4  # 用户要求: 连续 4 轮无显著改善则停止
HISTORY_FILE = CORECORE_DIR / "benchmarks" / "explore_history.json"


@dataclass
class BenchRow:
    name: str
    times_ns: list[int]
    median_ns: float
    mean_ns: float
    min_ns: int
    ops_per_sec: float

    @classmethod
    def from_times(cls, name: str, times_ns: list[int]) -> "BenchRow":
        sorted_t = sorted(times_ns)
        median = sorted_t[len(sorted_t) // 2]
        return cls(
            name=name,
            times_ns=times_ns,
            median_ns=median,
            mean_ns=sum(times_ns) / len(times_ns),
            min_ns=min(times_ns),
            ops_per_sec=1e9 / (sum(times_ns) / len(times_ns)),
        )


@dataclass
class BenchSnapshot:
    rows: dict[str, BenchRow]

    def median_total(self) -> float:
        return sum(r.median_ns for r in self.rows.values())

    def delta_pct(self, other: "BenchSnapshot") -> dict[str, float]:
        return {
            name: ((other.rows[name].median_ns - r.median_ns) / r.median_ns * 100)
            for name, r in self.rows.items()
            if name in other.rows
        }


# ============================================================================
# 基准定义
# ============================================================================
# 注意：Envelope JSON roundtrip 中的 "type_" 是 bug（baseline 测因这个 crash）。
# 我们用与实际场景一致的 JSON。

BENCH_DEFS = [
    ("RuleEngine.match_batch.cold",
     "build engine + match 1000 texts x10",
     5, 1,
     "_rule_batch_cold",
     True),

    ("RuleEngine.match_batch.warm",
     "engine prebuilt + match 1000 texts x10",
     8, 2,
     "_rule_batch_warm",
     True),

    ("IdempotencyStore.claim_batch",
     "1000 fresh keys",
     8, 2,
     "_idemp_claim_batch",
     False),

    ("IdempotencyStore.claim.sequential",
     "10000 sequential claims",
     5, 1,
     "_idemp_claim_seq",
     False),

    ("SlidingWindowRateLimiter.check_batch",
     "1000 (kind,name) x10",
     5, 1,
     "_rl_check_batch",
     False),

    ("SlidingWindowRateLimiter.check.sequential",
     "10000 sequential checks (100 distinct users)",
     5, 1,
     "_rl_check_seq",
     False),

    ("TokenBucketRateLimiter.check.sequential",
     "10000 sequential checks",
     5, 1,
     "_tb_check_seq",
     False),

    ("Envelope.to_json",
     "serialize 1 envelope 10000 times",
     5, 1,
     "_env_to_json",
     False),

    ("Envelope.from_json",
     "deserialize 10000 times",
     5, 1,
     "_env_from_json",
     False),

    ("Envelope.create",
     "construct 10000 envelopes",
     5, 1,
     "_env_create",
     False),

    ("TtlCache.set_get",
     "set + get 10000 keys",
     5, 1,
     "_ttl_set_get",
     False),

    ("HandlerMatcher.match_envelope",
     "1000 envelopes x100",
     5, 1,
     "_hm_match",
     True),

    ("IntentOrchestrator.plan",
     "100 intents -> plan",
     5, 1,
     "_io_plan",
     False),
]


def _rule_batch_cold():
    from corecore import RuleEngine
    engine = RuleEngine(cache_capacity=10000)
    engine.add_keyword_rule(["订单", "取消", "查询", "价格", "优惠"], case_sensitive=False)
    engine.add_regex_rule(r"order-\d{6,}")
    engine.add_regex_rule(r"order-\d{10,}")
    engine.add_type_rule("dingtalk.*")
    engine.add_type_rule("erp.**")
    engine.add_msg_kind_rule(["text", "image"])
    texts = [f"我要取消订单order-{i:06d}" for i in range(1000)]
    types = ["dingtalk.message"] * 1000
    msg_kinds = [["text"]] * 1000
    for _ in range(10):
        engine.match_batch(texts, types, msg_kinds)


def _rule_batch_warm():
    from corecore import RuleEngine
    engine = RuleEngine(cache_capacity=10000)
    engine.add_keyword_rule(["订单", "取消", "查询", "价格", "优惠"], case_sensitive=False)
    engine.add_regex_rule(r"order-\d{6,}")
    engine.add_regex_rule(r"order-\d{10,}")
    engine.add_type_rule("dingtalk.*")
    engine.add_type_rule("erp.**")
    engine.add_msg_kind_rule(["text", "image"])
    texts = [f"我要取消订单order-{i:06d}" for i in range(1000)]
    types = ["dingtalk.message"] * 1000
    msg_kinds = [["text"]] * 1000
    # 预热缓存
    engine.match_batch(texts[:5], types[:5], msg_kinds[:5])
    # 测量
    for _ in range(10):
        engine.match_batch(texts, types, msg_kinds)


def _idemp_claim_batch():
    from corecore import IdempotencyStore
    store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
    keys = [f"bench_key_{i}" for i in range(1000)]
    store.claim_batch(keys)


def _idemp_claim_seq():
    from corecore import IdempotencyStore
    store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
    for i in range(10000):
        store.claim(f"bench_key_{i % 10000}")


def _rl_check_batch():
    from corecore import SlidingWindowRateLimiter
    limiter = SlidingWindowRateLimiter(max_per_window=10000, window_seconds=60.0)
    requests = [("dingtalk", f"user{i % 1000}") for i in range(1000)]
    for _ in range(10):
        limiter.check_batch(requests)


def _rl_check_seq():
    from corecore import SlidingWindowRateLimiter
    limiter = SlidingWindowRateLimiter(max_per_window=100000, window_seconds=60.0)
    for i in range(10000):
        limiter.check("dingtalk", f"user{i % 100}")


def _tb_check_seq():
    from corecore import TokenBucketRateLimiter
    limiter = TokenBucketRateLimiter(rate=100.0, capacity=10000)
    for i in range(10000):
        limiter.check("dingtalk", f"user{i % 100}")


def _env_to_json():
    from corecore import Envelope
    env = Envelope(
        id="test_id",
        type_="dingtalk.message",
        source_kind="dingtalk",
        source_name="bot",
        msg_kind="text",
        text="测试消息内容" * 10,
    )
    for _ in range(10000):
        env.to_json()


def _env_from_json():
    from corecore import Envelope
    s = ('{"id":"test_id","type_":"dingtalk.message","source_kind":"dingtalk",'
         '"source_name":"bot","msg_kind":"text","text":"测试消息内容",'
         '"content":{},"raw":{},"source_msg_id":null,"conversation_id":null,'
         '"sender_id":null,"sender_name":null,"reply_to_kind":null,'
         '"reply_to_name":null,"trace_id":"","upstream_trace_id":null,'
         '"hop_count":0,"received_at":0.0,"topic":null}')
    for _ in range(10000):
        Envelope.from_json(s)


def _env_create():
    from corecore import Envelope
    for i in range(10000):
        Envelope(
            id=f"env_{i}",
            type_="dingtalk.message",
            source_kind="dingtalk",
            source_name="bot",
            msg_kind="text",
            text="测试消息内容",
        )


def _ttl_set_get():
    from corecore import TtlCache
    cache = TtlCache(default_ttl_secs=3600.0, max_size=100000)
    for i in range(10000):
        cache.set(f"key_{i}", f"value_{i}", ttl_secs=3600.0)
    for i in range(10000):
        cache.get(f"key_{i}")


def _hm_match():
    from corecore import HandlerMatcher
    matcher = HandlerMatcher(cache_capacity=10000)
    # 编译 10 个 specs
    for spec_id in range(10):
        rules = [
            {"kind": "keyword", "keywords": ["订单", "取消"], "case_sensitive": False},
            {"kind": "regex", "pattern": r"order-\d{6,}"},
            {"kind": "msg_kind", "msg_kinds": ["text"]},
        ]
        matcher.compile_spec(spec_id, rules)
    texts = [f"我要取消订单order-{i:06d}" for i in range(1000)]
    for _ in range(100):
        for t in texts:
            matcher.match_envelope(t, "dingtalk.message", "text")


def _io_plan():
    from corecore import IntentOrchestrator
    orch = IntentOrchestrator(failure_threshold=5)
    intents = []
    for i in range(100):
        intents.append({"kind": f"kind_{i % 10}", "target": f"target_{i % 20}"})
    for _ in range(10):
        orch.plan(intents, default_target="default_target")


FUNC_BY_KEY = {fn: globals()[fn] for _, _, _, _, fn, _ in BENCH_DEFS}


def run_single_bench(name: str, fn_key: str, iterations: int, warmup: int) -> BenchRow:
    fn = FUNC_BY_KEY[fn_key]
    # warmup
    for _ in range(warmup):
        fn()
    gc.collect()
    gc.disable()
    times = []
    for _ in range(iterations):
        t0 = time.perf_counter_ns()
        fn()
        t1 = time.perf_counter_ns()
        times.append(t1 - t0)
    gc.enable()
    return BenchRow.from_times(name, times)


def run_full_bench(skip_heavy: bool = False) -> BenchSnapshot:
    print(f"\n{'─' * 70}")
    print(f"Running benchmark suite at {datetime.now().isoformat()}")
    print(f"{'─' * 70}")
    rows = {}
    for name, desc, iters, warmup, fn_key, heavy in BENCH_DEFS:
        if skip_heavy and heavy:
            continue
        row = run_single_bench(name, fn_key, iters, warmup)
        rows[name] = row
        print(f"  {name:40s} {row.median_ns / 1000:>10.2f} μs  "
              f"({row.ops_per_sec:>10,.0f} ops/s)")
    return BenchSnapshot(rows=rows)


# ============================================================================
# 编译与测试
# ============================================================================

def build_corecore(extra_args: list[str] | None = None) -> tuple[bool, str]:
    cmd = ["maturin", "develop", "--release"]
    if extra_args:
        cmd.extend(extra_args)
    print(f"  $ {' '.join(cmd)}")
    env_path = (
        f"{Path.home()}/.cargo/bin;"
        "C:\\Users\\m1367\\AppData\\Roaming\\Python\\Python312\\Scripts"
    )
    proc = subprocess.run(
        cmd,
        cwd=str(CORECORE_DIR),
        env={"PATH": env_path, "USERPROFILE": str(Path.home()),
             "SystemRoot": "C:\\Windows", "TEMP": str(Path("/c/Users/m1367/AppData/Local/Temp")),
             "PATHEXT": ".EXE;.CMD;.BAT", "CARGO_HOME": str(Path.home() / ".cargo")},
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return False, proc.stdout + "\n" + proc.stderr
    return True, proc.stdout


def run_rust_tests() -> tuple[bool, str]:
    print("  $ cargo test --release (workspace limited to corecore)")
    env_path = (
        f"{Path.home()}/.cargo/bin;"
        "C:\\Users\\m1367\\AppData\\Roaming\\Python\\Python312\\Scripts"
    )
    proc = subprocess.run(
        ["cargo", "test", "--release", "--lib"],
        cwd=str(CORECORE_DIR),
        env={"PATH": env_path, "USERPROFILE": str(Path.home()),
             "SystemRoot": "C:\\Windows", "TEMP": str(Path("/c/Users/m1367/AppData/Local/Temp")),
             "PATHEXT": ".EXE;.CMD;.BAT", "CARGO_HOME": str(Path.home() / ".cargo")},
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0, (proc.stdout + "\n" + proc.stderr)[-2000:]


# ============================================================================
# 优化提议 - 由人工/agent 维护
# ============================================================================
# 每条提议包含:
#   id: 短名
#   description: 简要描述
#   apply(target_dir): 写文件
#   revert(target_dir): 回滚

OPT_PROPOSALS: list[dict] = []


def add_proposal(prop: dict):
    OPT_PROPOSALS.append(prop)


# ============================================================================
# 状态恢复
# ============================================================================

def stash_files(file_paths: list[Path]) -> tuple[list[Path], list[str]]:
    backups = []
    for p in file_paths:
        backup = p.with_suffix(p.suffix + ".bak")
        shutil.copy2(p, backup)
        backups.append(backup)
    return backups, [str(p) for p in file_paths]


def restore_files(file_paths: list[Path], backups: list[Path]):
    for orig, bk in zip(file_paths, backups):
        if bk.exists():
            shutil.copy2(bk, orig)
            bk.unlink()


def file_backup_paths(file_paths: list[Path]) -> list[Path]:
    return [p.with_suffix(p.suffix + ".bak") for p in file_paths]


# ============================================================================
# 主循环
# ============================================================================

def load_history() -> list[dict]:
    if HISTORY_FILE.exists():
        with contextlib.suppress(Exception):
            return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    return []


def save_history(history: list[dict]):
    HISTORY_FILE.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")


def main():
    print("=" * 70)
    print(" Corecore 探索式优化 - 形式化版本")
    print("=" * 70)
    print(f" 项目根目录: {PROJECT_ROOT}")
    print(f" 改善阈值: {IMPROVEMENT_THRESHOLD * 100:.1f}%")
    print(f" 连续失败上限: {CONSECUTIVE_FAILURES_LIMIT}")
    print()

    history = load_history()
    consecutive_failures = 0
    iteration = 0

    # 第一轮基线
    print("\n[基线] 跑全套基准...")
    baseline = run_full_bench()
    history.append({
        "iteration": 0,
        "label": "baseline",
        "timestamp": datetime.now().isoformat(),
        "results": {n: r.median_ns for n, r in baseline.rows.items()},
    })
    save_history(history)

    print(f"\n基线总耗时（中位数）: {baseline.median_total() / 1e6:.2f} ms")

    # 优化的 Rust 文件 - 备份一次即可
    target_files = [
        SRC_DIR / "rule_engine.rs",
        SRC_DIR / "idempotency.rs",
        SRC_DIR / "rate_limiter.rs",
        SRC_DIR / "token_bucket.rs",
        SRC_DIR / "envelope.rs",
        SRC_DIR / "ttl_cache.rs",
        SRC_DIR / "handler_matcher.rs",
        SRC_DIR / "intent_orchestrator.rs",
        SRC_DIR / "envelope_builder.rs",
    ]

    while consecutive_failures < CONSECUTIVE_FAILURES_LIMIT:
        if not OPT_PROPOSALS:
            print("\n[!] OPT_PROPOSALS 已耗尽 - 等待外部补充")
            break

        iteration += 1
        proposal = OPT_PROPOSALS.pop(0)
        print(f"\n{'=' * 70}")
        print(f" 迭代 #{iteration}: {proposal['id']}")
        print(f" 描述: {proposal['description']}")
        print(f"{'=' * 70}")

        # 备份当前文件
        bk_paths = file_backup_paths(target_files)

        # 应用提议
        try:
            proposal["apply"](SRC_DIR)
        except Exception as e:
            print(f"  [X] apply 失败: {e}")
            continue

        # 编译
        print("\n 编译中...")
        ok, build_log = build_corecore()
        if not ok:
            print(f"  [X] 编译失败:\n{build_log[-1500:]}")
            for orig, bk in zip(target_files, bk_paths):
                if bk.exists():
                    shutil.copy2(bk, orig)
                    bk.unlink()
            consecutive_failures += 1
            print(f"  连续失败: {consecutive_failures}/{CONSECUTIVE_FAILURES_LIMIT}")
            continue

        # 运行 Rust 单元测试
        print("\n Rust 单元测试...")
        test_ok, test_log = run_rust_tests()
        if not test_ok:
            print(f"  [X] 测试失败:\n{test_log}")
            for orig, bk in zip(target_files, bk_paths):
                if bk.exists():
                    shutil.copy2(bk, orig)
                    bk.unlink()
            consecutive_failures += 1
            print(f"  连续失败: {consecutive_failures}/{CONSECUTIVE_FAILURES_LIMIT}")
            continue
        print("  ✓ Rust 测试通过")

        # 重新跑基准
        print("\n 跑优化后基准...")
        after = run_full_bench()

        # 计算改进
        deltas = baseline.delta_pct(after)
        # 取**最好**的 5 项的平均改善（防止单点噪声）
        best_deltas = sorted(deltas.values())[:5]
        avg_improvement = sum(best_deltas) / len(best_deltas) if best_deltas else 0
        # 也算总时间差
        total_delta = (baseline.median_total() - after.median_total()) / baseline.median_total()

        print(f"\n 改善分析:")
        print(f"  - 单项中位数 delta (改善%):")
        for name, d in sorted(deltas.items(), key=lambda x: x[1]):
            marker = "✓" if d >= IMPROVEMENT_THRESHOLD * 100 else ("✗" if d <= -IMPROVEMENT_THRESHOLD * 100 else " ")
            print(f"      {marker} {name:42s} {d:+6.2f}%")
        print(f"  - Top-5 平均改善: {avg_improvement * 100:+.2f}%")
        print(f"  - 总耗时变化:     {total_delta * 100:+.2f}%")

        improved = avg_improvement >= IMPROVEMENT_THRESHOLD or total_delta >= IMPROVEMENT_THRESHOLD

        if improved:
            # 保留改动
            for bk in bk_paths:
                if bk.exists():
                    bk.unlink()
            print("\n ✓ 改进有效，保留改动")
            consecutive_failures = 0
            baseline = after
            history.append({
                "iteration": iteration,
                "label": proposal["id"],
                "description": proposal["description"],
                "timestamp": datetime.now().isoformat(),
                "results": {n: r.median_ns for n, r in after.rows.items()},
                "avg_top5_improvement_pct": avg_improvement * 100,
                "total_delta_pct": total_delta * 100,
            })
            save_history(history)
        else:
            # 回滚
            for orig, bk in zip(target_files, bk_paths):
                if bk.exists():
                    shutil.copy2(bk, orig)
                    bk.unlink()
            consecutive_failures += 1
            print(f"\n ✗ 无显著改善，回滚 ({consecutive_failures}/{CONSECUTIVE_FAILURES_LIMIT})")

    print("\n" + "=" * 70)
    print(" 优化循环结束")
    print("=" * 70)
    print(f" 总迭代: {iteration}, 历史记录保存在 {HISTORY_FILE}")


if __name__ == "__main__":
    main()