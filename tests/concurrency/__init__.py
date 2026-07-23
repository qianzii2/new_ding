# tests/concurrency

"""并发 / 竞态 / 高并发场景的测试.

与 tests/unit/ 的区别:本目录关注 asyncio Task 之间的竞态、注册期与运行期交叠、
GC/TTL 边界等"难以稳定重现"的故障。这些用例:
- 默认被标记 @pytest.mark.concurrency
- 在 PR 门禁里跑;在 nightly job 里与 chaos/ 一起以更高并发重跑
- 失败时常 flaky,需要重放机制;若连续 3 次本地跑可复现,应转为单元测试
"""
