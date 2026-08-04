# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""FlatBuffers vs msgspec JSON 序列化性能评估.

该 benchmark 用于评估 FlatBuffers 是否值得在生产环境中使用。
FlatBuffers 需要:
  1. 安装 flatc 编译器
  2. corecore/Cargo.toml 启用 flatbuffers feature
  3. 运行: cargo build --features flatbuffers

如果 FlatBuffers 不可用，测试会被跳过。
"""

from __future__ import annotations

import msgspec
import pytest

from corepkg.contracts.envelope import Envelope, SourceRef, Target
from corepkg.contracts.semantic import topic_from_type

pytestmark = [pytest.mark.benchmark, pytest.mark.contract]


def _is_flatbuffers_available() -> bool:
    """检测 FlatBuffers 是否可用."""
    try:
        from corecore import envelope_to_bytes
        from corecore import bytes_to_envelope
        return True
    except (ImportError, Exception):
        return False


FLATBUFFERS_AVAILABLE = _is_flatbuffers_available()


@pytest.fixture(scope="module")
def env_sample() -> Envelope:
    """构造一个接近真实使用形态的 Envelope."""
    return Envelope(
        id="test_env_001",
        type="order.query",
        text="查一下订单 12345，用户名：张三，金额：999.99元",
        source=SourceRef(kind="dingtalk", name="order_bot"),
        msg_kind="text",
        source_msg_id="msg_12345",
        sender_id="user_001",
        sender_name="张三",
        topic=topic_from_type("order.query"),
        trace_id="trace_abc123",
        hop_count=1,
        content={"order_id": "12345", "user_name": "张三"},
        raw={"original": "data"},
    )


@pytest.fixture(scope="module")
def env_sample_large() -> Envelope:
    """构造一个大 payload 的 Envelope (模拟复杂消息)."""
    content = {f"key_{i}": f"value_{i}" * 10 for i in range(50)}
    return Envelope(
        id="test_env_large",
        type="order.query",
        text="这是一条很长很长的消息内容，用于测试大数据量场景。" * 100,
        source=SourceRef(kind="dingtalk", name="order_bot"),
        msg_kind="text",
        content=content,
    )


class TestFlatBuffersVsJson:
    """对比 FlatBuffers 和 msgspec JSON 的序列化性能."""

    @staticmethod
    def test_json_encode_size(benchmark, env_sample: Envelope) -> None:
        """JSON 编码后的字节大小."""
        result = benchmark(msgspec.json.encode, env_sample)
        assert isinstance(result, bytes)
        # 存储结果用于后续对比
        benchmark.extra_info["json_size"] = len(result)

    @staticmethod
    @pytest.mark.skipif(not FLATBUFFERS_AVAILABLE, reason="FlatBuffers 未安装")
    def test_flatbuffers_encode_size(benchmark, env_sample: Envelope) -> None:
        """FlatBuffers 编码后的字节大小."""
        from corecore import envelope_to_bytes

        result = benchmark(envelope_to_bytes, env_sample)
        assert isinstance(result, bytes)
        # 存储结果用于后续对比
        benchmark.extra_info["fb_size"] = len(result)

    @staticmethod
    def test_json_encode_speed(benchmark, env_sample: Envelope) -> None:
        """JSON 编码速度 (基准)."""
        result = benchmark(msgspec.json.encode, env_sample)
        assert isinstance(result, bytes)

    @staticmethod
    @pytest.mark.skipif(not FLATBUFFERS_AVAILABLE, reason="FlatBuffers 未安装")
    def test_flatbuffers_encode_speed(benchmark, env_sample: Envelope) -> None:
        """FlatBuffers 编码速度."""
        from corecore import envelope_to_bytes

        result = benchmark(envelope_to_bytes, env_sample)
        assert isinstance(result, bytes)

    @staticmethod
    def test_json_decode_speed(benchmark, env_sample: Envelope) -> None:
        """JSON 解码速度 (基准)."""
        raw = msgspec.json.encode(env_sample)
        result = benchmark(msgspec.json.decode, raw, type=Envelope)
        assert isinstance(result, Envelope)

    @staticmethod
    @pytest.mark.skipif(not FLATBUFFERS_AVAILABLE, reason="FlatBuffers 未安装")
    def test_flatbuffers_decode_speed(benchmark, env_sample: Envelope) -> None:
        """FlatBuffers 解码速度."""
        from corecore import envelope_to_bytes, bytes_to_envelope

        raw = envelope_to_bytes(env_sample)
        result = benchmark(bytes_to_envelope, raw)
        assert isinstance(result, Envelope)

    @staticmethod
    def test_json_roundtrip(benchmark, env_sample: Envelope) -> None:
        """JSON 往返编码+解码 (基准)."""
        def _roundtrip() -> Envelope:
            return msgspec.json.decode(msgspec.json.encode(env_sample), type=Envelope)

        benchmark(_roundtrip)

    @staticmethod
    @pytest.mark.skipif(not FLATBUFFERS_AVAILABLE, reason="FlatBuffers 未安装")
    def test_flatbuffers_roundtrip(benchmark, env_sample: Envelope) -> None:
        """FlatBuffers 往返编码+解码."""
        from corecore import envelope_to_bytes, bytes_to_envelope

        def _roundtrip() -> Envelope:
            return bytes_to_envelope(envelope_to_bytes(env_sample))

        benchmark(_roundtrip)

    # ============= 大 payload 测试 =============

    @staticmethod
    def test_json_encode_speed_large(benchmark, env_sample_large: Envelope) -> None:
        """大 payload JSON 编码速度."""
        result = benchmark(msgspec.json.encode, env_sample_large)
        assert isinstance(result, bytes)

    @staticmethod
    @pytest.mark.skipif(not FLATBUFFERS_AVAILABLE, reason="FlatBuffers 未安装")
    def test_flatbuffers_encode_speed_large(benchmark, env_sample_large: Envelope) -> None:
        """大 payload FlatBuffers 编码速度."""
        from corecore import envelope_to_bytes

        result = benchmark(envelope_to_bytes, env_sample_large)
        assert isinstance(result, bytes)


class TestFlatBuffersDecision:
    """FlatBuffers 评估结论生成器.

    运行此测试生成评估报告，帮助决定是否使用 FlatBuffers。
    """

    @staticmethod
    def test_generate_evaluation_report(capsys) -> None:
        """生成 FlatBuffers 评估报告.

        运行方式:
            pytest tests/benchmark/corepkg/test_flatbuffers_eval.py -v -s

        报告内容:
            - FlatBuffers 是否可用
            - 序列化大小对比
            - 性能对比结论
        """
        print("\n" + "=" * 60)
        print("FlatBuffers 性能评估报告")
        print("=" * 60)

        print(f"\nFlatBuffers 可用: {FLATBUFFERS_AVAILABLE}")

        if not FLATBUFFERS_AVAILABLE:
            print("\n请按以下步骤启用 FlatBuffers:")
            print("  1. 安装 flatc 编译器:")
            print("     - macOS: brew install flatbuffers")
            print("     - Linux: apt install flatbuffers")
            print("     - Windows: https://github.com/google/flatbuffers/releases")
            print("  2. 构建 corecore:")
            print("     cd corecore && cargo build --features flatbuffers")
            print("  3. 重新运行 benchmark")
            print("=" * 60)
            return

        from corecore import envelope_to_bytes, bytes_to_envelope

        # 创建测试数据
        env = Envelope(
            id="eval_env",
            type="order.query",
            text="测试消息内容",
            source=SourceRef(kind="dingtalk", name="bot"),
        )

        # 序列化
        json_bytes = msgspec.json.encode(env)
        fb_bytes = envelope_to_bytes(env)

        print(f"\n1. 序列化大小对比:")
        print(f"   - JSON:       {len(json_bytes)} bytes")
        print(f"   - FlatBuffers: {len(fb_bytes)} bytes")
        print(f"   - 差异:       {len(fb_bytes) - len(json_bytes)} bytes ({len(fb_bytes)/len(json_bytes)*100:.1f}%)")

        # 性能测试
        import timeit

        json_encode_time = timeit.timeit(lambda: msgspec.json.encode(env), number=10000) / 10000
        fb_encode_time = timeit.timeit(lambda: envelope_to_bytes(env), number=10000) / 10000

        json_decode_time = timeit.timeit(
            lambda: msgspec.json.decode(json_bytes, type=Envelope), number=10000
        ) / 10000
        fb_decode_time = timeit.timeit(
            lambda: bytes_to_envelope(fb_bytes), number=10000
        ) / 10000

        print(f"\n2. 编码速度对比 (10000次平均):")
        print(f"   - JSON:        {json_encode_time*1_000_000:.2f} us/op")
        print(f"   - FlatBuffers: {fb_encode_time*1_000_000:.2f} us/op")
        print(f"   - 提速比:      {json_encode_time/fb_encode_time:.2f}x")

        print(f"\n3. 解码速度对比 (10000次平均):")
        print(f"   - JSON:        {json_decode_time*1_000_000:.2f} us/op")
        print(f"   - FlatBuffers: {fb_decode_time*1_000_000:.2f} us/op")
        print(f"   - 提速比:      {json_decode_time/fb_decode_time:.2f}x")

        # 结论
        encode_speedup = json_encode_time / fb_encode_time
        decode_speedup = json_decode_time / fb_decode_time

        print(f"\n4. 评估结论:")
        if encode_speedup > 3 and decode_speedup > 5:
            print("   ✅ 推荐使用 FlatBuffers")
            print(f"   理由: 编码提速 {encode_speedup:.1f}x，解码提速 {decode_speedup:.1f}x")
        elif encode_speedup > 1.5 or decode_speedup > 2:
            print("   ⚠️  可以考虑 FlatBuffers")
            print(f"   理由: 编码提速 {encode_speedup:.1f}x，解码提速 {decode_speedup:.1f}x")
            print("   注意: FFI 开销可能影响小消息场景")
        else:
            print("   ❌ 保持 msgspec JSON")
            print("   理由: FlatBuffers 提速不明显，引入额外复杂度")

        print("=" * 60)


__all__ = ["TestFlatBuffersVsJson", "TestFlatBuffersDecision", "FLATBUFFERS_AVAILABLE"]
