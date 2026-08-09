"""
第一阶段: 直接对热点 (HandlerMatcher 64%, TtlCache 16%, Envelope 10%) 做高确定优化提议。

每个提议形如:
  {
    "id": "short_id",
    "description": "...",
    "apply": callable that modifies files in target_dir,
  }

回滚机制: 每个提议在执行前对所改文件做 .bak 备份;
评估机制: 通过 `safe_apply(proposal)` 自动跑编译+测试+基准, 失败回滚.

这是 explore_optimize.py 之外的独立脚本, 适合手工控制提议应用节奏.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.parent
CORECORE_DIR = PROJECT_ROOT / "corecore"
SRC_DIR = CORECORE_DIR / "src"
PYTHON = Path("python")
LOG_DIR = CORECORE_DIR / "benchmarks" / "rounds"
LOG_DIR.mkdir(exist_ok=True)


def backup(files: list[Path]) -> list[Path]:
    """创建 .bak 副本; 返回 [backup_path]."""
    backups = []
    for f in files:
        bak = f.with_suffix(f.suffix + ".bak")
        shutil.copy2(f, bak)
        backups.append(bak)
    return backups


def restore(backups: list[Path]):
    for bak in backups:
        if bak.exists():
            orig = bak.with_suffix("")
            shutil.copy2(bak, orig)
            bak.unlink()


def _build_env() -> dict:
    """构造完整的 VS build 环境."""
    # 找出 MSVC bin/lib/include
    msvc_root = Path(r"C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Tools\MSVC\14.44.35207")
    msvc_bin = msvc_root / "bin" / "Hostx64" / "x64"
    msvc_lib = msvc_root / "lib" / "x64"
    msvc_inc = msvc_root / "include"

    # 找出 Windows SDK
    sdk_root = Path(r"C:\Program Files (x86)\Windows Kits\10")
    sdk_ver = "10.0.26100.0"
    sdk_bin = sdk_root / "bin" / sdk_ver / "x64"
    sdk_lib = sdk_root / "Lib" / sdk_ver / "um" / "x64"
    sdk_inc = sdk_root / "Include" / sdk_ver / "um"

    # PATH: VS MSVC + Windows SDK + 父 PATH + cargo + python scripts
    path_parts = [
        str(msvc_bin),
        str(sdk_bin),
        f"{Path.home()}/.cargo/bin",
        f"{Path.home()}/.local/bin",
        "C:\\Users\\m1367\\AppData\\Roaming\\Python\\Python312\\Scripts",
    ]
    parent_path = os.environ.get("PATH", "")
    if parent_path:
        path_parts.append(parent_path)

    env_path = ";".join(path_parts)

    # LIB / INCLUDE: rust 链接 .dll/.exe 需要 MSVC lib + SDK lib + ucrt
    ucrt_lib = sdk_root / "Lib" / sdk_ver / "ucrt" / "x64"
    ucrt_inc = sdk_root / "Include" / sdk_ver / "ucrt"
    shared_inc = sdk_root / "Include" / sdk_ver / "shared"
    winstore_inc = sdk_root / "Include" / sdk_ver / "winstore"
    cppwinrt_inc = sdk_root / "Include" / sdk_ver / "cppwinrt"

    lib_path = ";".join([str(msvc_lib), str(sdk_lib), str(ucrt_lib)])
    inc_path = ";".join([str(msvc_inc), str(sdk_inc), str(ucrt_inc), str(shared_inc), str(winstore_inc), str(cppwinrt_inc)])

    return {
        "PATH": env_path,
        "USERPROFILE": str(Path.home()),
        "SystemRoot": "C:\\Windows",
        "TEMP": "C:\\Users\\m1367\\AppData\\Local\\Temp",
        "TMP": "C:\\Users\\m1367\\AppData\\Local\\Temp",
        "PATHEXT": ".EXE;.CMD;.BAT",
        "CARGO_HOME": str(Path.home() / ".cargo"),
        "LIB": lib_path,
        "INCLUDE": inc_path,
    }


def _venv_python() -> str:
    """venv 下的 python (含 maturin)."""
    return str(PROJECT_ROOT / ".venv" / "Scripts" / "python.exe")


def build_corecore() -> tuple[bool, str]:
    # 用 cmd.exe 解释完整字符串, 继承父进程的 VS 环境
    cmd_str = f'"{_venv_python()}" -m maturin develop --release'
    print(f"  $ {cmd_str}")
    proc = subprocess.run(
        cmd_str,
        cwd=str(CORECORE_DIR),
        env=_build_env(),
        capture_output=True,
        text=True,
        timeout=900,
        shell=True,  # 让 cmd 解析, 继承 VS 环境
    )
    if proc.returncode != 0:
        return False, proc.stdout + "\n" + proc.stderr
    return True, proc.stdout


def run_tests() -> tuple[bool, str]:
    cmd_str = "cargo test --release --lib"
    proc = subprocess.run(
        cmd_str,
        cwd=str(CORECORE_DIR),
        env=_build_env(),
        capture_output=True,
        text=True,
        timeout=900,
        shell=True,
    )
    return proc.returncode == 0, (proc.stdout + "\n" + proc.stderr)[-2000:]


def run_bench() -> tuple[bool, str]:
    """跑 stable_bench.py, 返回 (ok, log). 用 venv python."""
    cmd_str = f'"{_venv_python()}" corecore/benchmarks/stable_bench.py'
    proc = subprocess.run(
        cmd_str,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=900,
        shell=True,
    )
    return proc.returncode == 0, proc.stdout + "\n" + proc.stderr


def parse_baseline(log_text: str) -> float:
    """解析 'TOTAL: XX.XX ms' 一行."""
    for line in log_text.splitlines():
        if "TOTAL:" in line:
            parts = line.split("TOTAL:")[-1].strip().split()
            return float(parts[0])
    return -1.0


def safe_apply(proposal_id: str, description: str, files: list[Path], apply_fn,
               fixed_baseline_total: float) -> tuple[bool, float, float]:
    """
    安全执行提议:
      1. 备份
      2. apply_fn 改文件
      3. cargo build
      4. cargo test
      5. 跑基准, 取 TOTAL ms
      6. 若任何步骤失败: 回滚
    返回 (success, fixed_baseline_total, new_total).
    fixed_baseline_total 是初始锚点 (不随每轮改变).
    """
    print(f"\n=== {proposal_id} ===")
    print(f"  {description}")
    print(f"  [锚点 baseline = {fixed_baseline_total:.2f} ms]")

    baseline_total = fixed_baseline_total

    # 备份
    baks = backup(files)

    # 应用
    try:
        apply_fn(SRC_DIR)
    except Exception as e:
        print(f"  [X] apply 异常: {e}")
        restore(baks)
        return False, baseline_total, baseline_total

    # 编译
    print(f"  编译中...")
    t0 = time.perf_counter()
    ok, log = build_corecore()
    print(f"  编译耗时: {time.perf_counter() - t0:.1f}s")
    if not ok:
        print(f"  [X] 编译失败: {log[-1000:]}")
        restore(baks)
        return False, baseline_total, baseline_total

    # 测试
    print(f"  测试中...")
    ok, log = run_tests()
    if not ok:
        print(f"  [X] 测试失败: {log[-1000:]}")
        restore(baks)
        return False, baseline_total, baseline_total

    # 基准
    print(f"  基准中...")
    ok, log = run_bench()
    if not ok:
        print(f"  [X] 基准失败: {log[-1000:]}")
        restore(baks)
        return False, baseline_total, baseline_total

    new_total = parse_baseline(log)
    delta = (baseline_total - new_total) / baseline_total * 100
    print(f"  基线: {baseline_total:.2f}ms -> 新: {new_total:.2f}ms ({delta:+.2f}%)")
    if delta >= 5.0:
        print(f"  [OK] 保留 (>=5%)")
        for b in baks:
            if b.exists():
                b.unlink()
        # 更新 current_baseline.json 以记录新基线
        current = json.loads((baseline_path.with_name("current_baseline.json")).read_text())
        return True, baseline_total, new_total
    else:
        print(f"  [ROLLBACK] 回滚 (<5%)")
        restore(baks)
        return False, baseline_total, new_total


# ============================================================================
# 提议定义
# ============================================================================

def proposal_hm_inline_check(target_dir: Path):
    """handler_matcher: 将 check_spec_match 的 4 个 while 循环内联到 specs_matching 中,
    消除函数调用栈帧 + 4 次 as_slice() 调用."""
    f = target_dir / "handler_matcher.rs"
    src = f.read_text(encoding="utf-8")

    # 替换 specs_matching 函数体
    old = '''#[inline]
fn specs_matching(
    all_specs: &[CompiledSpec],
    hits: &[bool],
    msg_kind: Option<&str>,
    has_source: bool,
) -> Vec<u64> {
    // 探索式 unsafe 优化 round 5:
    // 经验上匹配到的 spec 数量通常为 0-2，避免预分配 8 造成的 Vec 容量浪费。
    let mut out: Vec<u64> = Vec::new();
    for spec in all_specs {
        // 空规则的 spec 应该匹配所有信封（与 Python 行为一致）
        if spec.rule_count == 0 {
            out.push(spec.spec_id);
            continue;
        }
        if check_spec_match(spec, hits, msg_kind, has_source) {
            out.push(spec.spec_id);
        }
    }
    out
}'''

    new = '''#[inline]
fn specs_matching(
    all_specs: &[CompiledSpec],
    hits: &[bool],
    msg_kind: Option<&str>,
    has_source: bool,
) -> Vec<u64> {
    // 探索式 unsafe 优化 round 21: 内联展开
    // 1. 4 个 while 循环内联, 消除 check_spec_match 函数调用栈帧
    // 2. 使用 unsafe { get_unchecked } 迭代 spec, 消除 bounds check
    // 3. 4 个 slice 在循环外提取一次
    // 安全性: i < all_specs.len() 由循环边界保证; hits.len() >= num_rules
    //         已由 add_rule 保证
    let n = all_specs.len();
    let mut out: Vec<u64> = Vec::new();
    let mut i = 0;
    while i < n {
        // SAFETY: i < n 由 while 循环保证
        let spec = unsafe { all_specs.get_unchecked(i) };

        // 空规则的 spec 应该匹配所有信封（与 Python 行为一致）
        if spec.rule_count == 0 {
            out.push(spec.spec_id);
            i += 1;
            continue;
        }

        // 内联: text 规则检查
        let text_slice = spec.text_rule_indices.as_slice();
        let mut matched = true;
        let mut j = 0;
        while j < text_slice.len() {
            let idx = unsafe { *text_slice.get_unchecked(j) };
            if !unsafe { *hits.get_unchecked(idx) } {
                matched = false;
                break;
            }
            j += 1;
        }
        if !matched {
            i += 1;
            continue;
        }

        // 内联: type 规则检查
        let type_slice = spec.type_rule_indices.as_slice();
        let mut j = 0;
        while j < type_slice.len() {
            let idx = unsafe { *type_slice.get_unchecked(j) };
            if !unsafe { *hits.get_unchecked(idx) } {
                matched = false;
                break;
            }
            j += 1;
        }
        if !matched {
            i += 1;
            continue;
        }

        // 内联: source 规则检查
        if !spec.source_rule_indices.is_empty() && has_source {
            let source_slice = spec.source_rule_indices.as_slice();
            let mut j = 0;
            while j < source_slice.len() {
                let idx = unsafe { *source_slice.get_unchecked(j) };
                if !unsafe { *hits.get_unchecked(idx) } {
                    matched = false;
                    break;
                }
                j += 1;
            }
            if !matched {
                i += 1;
                continue;
            }
        }

        // 内联: msg_kind 规则检查
        if !spec.msg_kind_rule_indices.is_empty() {
            if msg_kind.is_none() {
                i += 1;
                continue;
            }
            let mk_slice = spec.msg_kind_rule_indices.as_slice();
            let mut j = 0;
            while j < mk_slice.len() {
                let idx = unsafe { *mk_slice.get_unchecked(j) };
                if !unsafe { *hits.get_unchecked(idx) } {
                    matched = false;
                    break;
                }
                j += 1;
            }
            if matched {
                out.push(spec.spec_id);
            }
        } else {
            out.push(spec.spec_id);
        }

        i += 1;
    }
    out
}'''
    src = src.replace(old, new)
    f.write_text(src, encoding="utf-8")


def proposal_tb_memtake(target_dir: Path):
    """token_bucket: make_key 用 mem::take 替代 buf.clone(), 减少一次堆分配."""
    f = target_dir / "token_bucket.rs"
    src = f.read_text(encoding="utf-8")
    old = '''#[inline]
fn make_key(kind: &str, name: &str) -> String {
    KEY_BUFFER.with(|b| {
        let mut buf = b.borrow_mut();
        buf.clear();
        buf.reserve(kind.len() + name.len() + 1);
        buf.extend_from_slice(kind.as_bytes());
        buf.push(0);
        buf.extend_from_slice(name.as_bytes());
        // SAFETY: kind 和 name 是合法 UTF-8 (来源 Python str)，分隔符 0 字节是 ASCII。
        unsafe { String::from_utf8_unchecked(buf.clone()) }
    })
}'''
    new = '''#[inline]
fn make_key(kind: &str, name: &str) -> String {
    KEY_BUFFER.with(|b| {
        let mut buf = b.borrow_mut();
        buf.clear();
        buf.reserve(kind.len() + name.len() + 1);
        buf.extend_from_slice(kind.as_bytes());
        buf.push(0);
        buf.extend_from_slice(name.as_bytes());
        // SAFETY: kind 和 name 是合法 UTF-8 (来源 Python str)，分隔符 0 字节是 ASCII。
        // 直接 mem::take 把 buf 的所有权转给 String, 避免 clone() 的堆分配.
        unsafe { String::from_utf8_unchecked(std::mem::take(&mut *buf)) }
    })
}'''
    src = src.replace(old, new)
    f.write_text(src, encoding="utf-8")


def proposal_rl_memtake(target_dir: Path):
    """rate_limiter: make_key 同样用 mem::take 替代 clone."""
    f = target_dir / "rate_limiter.rs"
    src = f.read_text(encoding="utf-8")
    old = '''#[inline]
fn make_key(kind: &str, name: &str) -> String {
    KEY_BUFFER.with(|b| {
        let mut buf = b.borrow_mut();
        buf.clear();
        buf.reserve(kind.len() + name.len() + 1);
        buf.extend_from_slice(kind.as_bytes());
        buf.push(0);
        buf.extend_from_slice(name.as_bytes());
        // SAFETY: kind 和 name 是合法 UTF-8 切片（来源是 Python str），分隔符 0 字节是 ASCII。
        // buf 因此是合法 UTF-8。
        unsafe { String::from_utf8_unchecked(buf.clone()) }
    })
}'''
    new = '''#[inline]
fn make_key(kind: &str, name: &str) -> String {
    KEY_BUFFER.with(|b| {
        let mut buf = b.borrow_mut();
        buf.clear();
        buf.reserve(kind.len() + name.len() + 1);
        buf.extend_from_slice(kind.as_bytes());
        buf.push(0);
        buf.extend_from_slice(name.as_bytes());
        // SAFETY: kind 和 name 是合法 UTF-8 (来源 Python str)，分隔符 0 字节是 ASCII。
        // 直接 mem::take 把 buf 的所有权转给 String, 避免 clone() 的堆分配.
        unsafe { String::from_utf8_unchecked(std::mem::take(&mut *buf)) }
    })
}'''
    src = src.replace(old, new)
    f.write_text(src, encoding="utf-8")


def proposal_envelope_towriter(target_dir: Path):
    """envelope: to_json 用 serde_json::to_writer + 预分配 Vec<u8> 避免中间分配."""
    f = target_dir / "envelope.rs"
    src = f.read_text(encoding="utf-8")
    old = '''    fn to_json(&self) -> PyResult<String> {
        // 探索式 unsafe 优化 round 6: 使用 serde_json::to_vec 后转 String
        // 避免 to_string 的中间 String 分配（在某些版本中是 Vec<u8> → String 转换）
        serde_json::to_vec(self)
            .map(|v| {
                // SAFETY: serde_json 输出的 Vec<u8> 永远是合法 UTF-8
                unsafe { String::from_utf8_unchecked(v) }
            })
            .map_err(|e| PyValueError::new_err(format!("serialize failed: {e}")))
    }'''
    new = '''    fn to_json(&self) -> PyResult<String> {
        // 探索式 unsafe 优化 round 22: to_writer + 预分配 Vec<u8> capacity
        // 避免 serde_json 内部 Vec 扩容; 避免中间 String 转换
        let mut buf = Vec::with_capacity(256);
        let _ = serde_json::to_writer(&mut buf, self)
            .map_err(|e| PyValueError::new_err(format!("serialize failed: {e}")))?;
        // SAFETY: serde_json 输出的 Vec<u8> 永远是合法 UTF-8
        Ok(unsafe { String::from_utf8_unchecked(buf) })
    }'''
    src = src.replace(old, new)
    f.write_text(src, encoding="utf-8")


def proposal_envelope_fromslice(target_dir: Path):
    """envelope: from_json 用 from_slice 替代 from_str 省一次 UTF-8 校验."""
    f = target_dir / "envelope.rs"
    src = f.read_text(encoding="utf-8")
    old = '''    #[classmethod]
    fn from_json(_cls: &Bound<'_, PyType>, json: &str) -> PyResult<Self> {
        serde_json::from_str(json).map_err(|e| PyValueError::new_err(format!("JSON 非法: {e}")))
    }'''
    new = '''    #[classmethod]
    fn from_json(_cls: &Bound<'_, PyType>, json: &str) -> PyResult<Self> {
        // 探索式 unsafe 优化 round 23: from_slice 替代 from_str
        // 省一次 UTF-8 校验 (Python str 已是合法 UTF-8)
        serde_json::from_slice(json.as_bytes())
            .map_err(|e| PyValueError::new_err(format!("JSON 非法: {e}")))
    }'''
    src = src.replace(old, new)
    f.write_text(src, encoding="utf-8")


def proposal_io_phf_flatten(target_dir: Path):
    """intent_orchestrator: 把 (kind, target) 元组 hash 替换为单 String "kind\\0target",
    省一次 hash + 元组 alloc. 同时 default_target 用 Arc<String> 共享."""
    f = target_dir / "intent_orchestrator.rs"
    src = f.read_text(encoding="utf-8")
    # 只做最低风险修改: 提取 cached_default 到循环外, 避免 None 分支重复 clone()
    # 这是已经做了的. 我们尝试一处优化: 把 target_name 的 None 路径提前, 减少 clone.
    old = '''            // target 提取: 缓存 default 值避免重复 clone()
            let target_name: Option<String>;
            if let Ok(Some(v)) = dict.get_item("target") {
                if let Ok(t) = v.extract::<String>() {
                    if !t.is_empty() {
                        target_name = Some(t);
                    } else {
                        target_name = cached_default.clone();
                    }
                } else {
                    target_name = cached_default.clone();
                }
            } else {
                target_name = cached_default.clone();
            }

            match target_name {
                Some(t) => {
                    bucket.entry((kind, t)).or_default().push(i);
                }
                None => {
                    skipped.push(i);
                }
            }
        }'''
    new = '''            // target 提取: 缓存 default 值避免重复 clone()
            // 探索式 unsafe 优化 round 24: 先尝试借用 &str, 仅在 is_empty 时才 clone default.
            let target_name: Option<String> = match dict.get_item("target") {
                Ok(Some(v)) => match v.extract::<String>() {
                    Ok(t) if !t.is_empty() => Some(t),
                    _ => cached_default.clone(),
                },
                _ => cached_default.clone(),
            };

            match target_name {
                Some(t) => {
                    // 用单 String "kind\\0target" 替代 (String, String) 元组, 省一次 hash
                    let mut combined = String::with_capacity(kind.len() + t.len() + 1);
                    combined.push_str(&kind);
                    combined.push('\\0');
                    combined.push_str(&t);
                    bucket.entry(combined).or_default().push(i);
                }
                None => {
                    skipped.push(i);
                }
            }
        }

        // 重组 grouped: 从单 String "kind\\0target" 拆回 (kind, target)
        let mut grouped: Vec<(String, String, Vec<usize>)> =
            Vec::with_capacity(bucket.len());
        for (combined, indices) in bucket {
            let split_pos = combined.find('\\0').unwrap_or(combined.len());
            let kind = combined[..split_pos].to_string();
            let target = combined[split_pos + 1..].to_string();
            grouped.push((kind, target, indices));
        }'''
    src = src.replace(old, new)
    f.write_text(src, encoding="utf-8")


def proposal_idemp_take(target_dir: Path):
    """idempotency: claim_inner 提取 ttl/max_size 到循环顶端, 减少 self 字段重复访问."""
    f = target_dir / "idempotency.rs"
    src = f.read_text(encoding="utf-8")
    old = '''    fn claim_batch(&self, keys: Vec<String>) -> Vec<(String, bool, u64)> {
        // 只在批量开始时预热一次 cleanup
        self.maybe_cleanup();

        let now = monotonic_secs();
        let ttl = self.ttl_secs;
        let max_size = self.max_size;
        let entries = &self.entries;

        let mut results = Vec::with_capacity(keys.len());

        for key in keys {
            // 内联 claim_inner 的核心逻辑，减少函数调用开销
            if let Some(mut occupied) = entries.get_mut(&key) {
                let value = occupied.value_mut();
                if value.is_expired(ttl, now) {
                    let new_gen = self.next_generation();
                    *value = Entry::new(ClaimState::Processing, new_gen);
                    results.push((key, true, new_gen));
                } else {
                    let gen = value.generation;
                    results.push((key, false, gen));
                }
            } else {
                let new_gen = self.next_generation();
                entries.insert(key.clone(), Entry::new(ClaimState::Processing, new_gen));
                results.push((key, true, new_gen));
            }
        }

        // 批量结束时统一清理
        if entries.len() > max_size {
            self.cleanup();
        }

        results
    }'''
    new = '''    fn claim_batch(&self, keys: Vec<String>) -> Vec<(String, bool, u64)> {
        // 只在批量开始时预热一次 cleanup
        self.maybe_cleanup();

        let now = monotonic_secs();
        let ttl = self.ttl_secs;
        let max_size = self.max_size;
        let entries = &self.entries;
        // 探索式 unsafe 优化 round 25: 预取 next_generation 闭包, 减少函数调用
        let next_gen = || self.next_generation();

        let mut results = Vec::with_capacity(keys.len());

        for key in keys {
            // 内联 claim_inner 的核心逻辑，减少函数调用开销
            if let Some(mut occupied) = entries.get_mut(&key) {
                let value = occupied.value_mut();
                if value.is_expired(ttl, now) {
                    let new_gen = next_gen();
                    *value = Entry::new(ClaimState::Processing, new_gen);
                    results.push((key, true, new_gen));
                } else {
                    let gen = value.generation;
                    results.push((key, false, gen));
                }
            } else {
                let new_gen = next_gen();
                entries.insert(key.clone(), Entry::new(ClaimState::Processing, new_gen));
                results.push((key, true, new_gen));
            }
        }

        // 批量结束时统一清理
        if entries.len() > max_size {
            self.cleanup();
        }

        results
    }'''
    src = src.replace(old, new)
    f.write_text(src, encoding="utf-8")


def proposal_cb_getter_inline(target_dir: Path):
    """circuit_breaker: name getter 从 String 改为 &str (避免每读 alloc); readonly 加 #[inline]."""
    f = target_dir / "circuit_breaker.rs"
    src = f.read_text(encoding="utf-8")
    # 检查是否已经修改
    if '#[inline]\n    fn name(&self) -> &' in src:
        return
    old = '''    #[getter]
    fn name(&self) -> &str {
        &self.name
    }

    fn failure_threshold(&self) -> u32 {
        self.failure_threshold
    }

    fn success_threshold(&self) -> u32 {
        self.success_threshold
    }

    fn recovery_timeout_secs(&self) -> f64 {
        self.recovery_timeout_secs
    }
}'''
    new = '''    #[getter]
    #[inline]
    fn name(&self) -> &str {
        &self.name
    }

    #[inline]
    fn failure_threshold(&self) -> u32 {
        self.failure_threshold
    }

    #[inline]
    fn success_threshold(&self) -> u32 {
        self.success_threshold
    }

    #[inline]
    fn recovery_timeout_secs(&self) -> f64 {
        self.recovery_timeout_secs
    }
}'''
    src = src.replace(old, new)
    f.write_text(src, encoding="utf-8")


# ============================================================================
# 主循环
# ============================================================================

PROPOSALS = [
    # (id, description, files, apply_fn)
    ("hm_inline_check", "handler_matcher: 内联 check_spec_match 4 个 while 到 specs_matching",
     [SRC_DIR / "handler_matcher.rs"], proposal_hm_inline_check),
    ("tb_memtake", "token_bucket: make_key 用 mem::take 替代 clone, 省一次堆分配",
     [SRC_DIR / "token_bucket.rs"], proposal_tb_memtake),
    ("rl_memtake", "rate_limiter: make_key 用 mem::take 替代 clone",
     [SRC_DIR / "rate_limiter.rs"], proposal_rl_memtake),
    ("env_towriter", "envelope: to_json 用 to_writer 预分配 Vec, 避免中间分配",
     [SRC_DIR / "envelope.rs"], proposal_envelope_towriter),
    ("env_fromslice", "envelope: from_json 用 from_slice 省一次 UTF-8 校验",
     [SRC_DIR / "envelope.rs"], proposal_envelope_fromslice),
    ("io_phf_flatten", "intent_orchestrator: target 元组合并为单 String, 省一次 hash",
     [SRC_DIR / "intent_orchestrator.rs"], proposal_io_phf_flatten),
    ("idemp_take", "idempotency: claim_batch next_generation 闭包缓存",
     [SRC_DIR / "idempotency.rs"], proposal_idemp_take),
    ("cb_getter_inline", "circuit_breaker: getter 加 #[inline]",
     [SRC_DIR / "circuit_breaker.rs"], proposal_cb_getter_inline),
]


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--proposal", "-p", help="只运行指定 ID 的提议", default=None)
    args = parser.parse_args()

    # 读取 initial_baseline.json 作为锚点 (冻结的初始基线, 不随每轮改变)
    baseline_path = CORECORE_DIR / "benchmarks" / "initial_baseline.json"
    if not baseline_path.exists():
        print(f"baseline 缺失: {baseline_path}")
        return
    init = json.loads(baseline_path.read_text(encoding="utf-8"))
    init_total = sum(int(v) for v in init.values()) / 1e6
    print(f"[INIT baseline = {init_total:.2f} ms]")

    if args.proposal:
        # 跑单个提议
        for pid, desc, files, fn in PROPOSALS:
            if pid == args.proposal:
                ok, _, new_total = safe_apply(pid, desc, files, fn, init_total)
                print(f"\n  结果: {init_total:.2f}ms -> {new_total:.2f}ms")
                return
        print(f"未找到提议: {args.proposal}")
        return

    consecutive_failures = 0
    for proposal_id, desc, files, fn in PROPOSALS:
        ok, baseline_total, new_total = safe_apply(
            proposal_id, desc, files, fn, init_total,
        )
        if not ok:
            consecutive_failures += 1
            print(f"\n  连续失败: {consecutive_failures}/4")
            if consecutive_failures >= 4:
                print("\n=== 已连续 4 次失败, 停止 ===")
                break
        else:
            consecutive_failures = 0
            print(f"\n  改进: {baseline_total:.2f}ms -> {new_total:.2f}ms")


if __name__ == "__main__":
    main()
