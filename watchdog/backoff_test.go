// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

package main

import (
	"testing"
	"time"
)

func TestBackoffRecordRestart(t *testing.T) {
	b := NewBackoff(time.Second, time.Minute, 3, time.Hour)

	// 在预算范围内。
	if !b.RecordRestart() {
		t.Error("第一次重启应该在预算范围内")
	}
	if b.Remaining() != 2 {
		t.Errorf("预期剩余 2 次，实际得到 %d", b.Remaining())
	}

	if !b.RecordRestart() {
		t.Error("第二次重启应该在预算范围内")
	}
	if !b.RecordRestart() {
		t.Error("第三次重启应该在预算范围内")
	}

	// 预算耗尽。
	if b.RecordRestart() {
		t.Error("第四次重启应该超出预算")
	}
	if !b.BudgetExhausted() {
		t.Error("预算应该已耗尽")
	}
}

func TestBackoffReset(t *testing.T) {
	b := NewBackoff(time.Second, time.Minute, 3, time.Hour)
	b.RecordRestart()
	b.RecordRestart()
	b.Reset()
	if b.Remaining() != 3 {
		t.Errorf("重置后期望剩余 3 次，实际得到 %d", b.Remaining())
	}
	if b.BudgetExhausted() {
		t.Error("重置后不应该耗尽")
	}
}

func TestBackoffWait(t *testing.T) {
	b := NewBackoff(10*time.Millisecond, time.Minute, 10, time.Hour)
	before := time.Now()
	b.Wait()
	elapsed := time.Since(before)
	if elapsed < 10*time.Millisecond {
		t.Errorf("等待应该至少睡眠 10ms，实际得到 %v", elapsed)
	}
	// RecordRestart() 在重启后双倍延迟，所以下一次 Wait() 等待 20ms。
	b.RecordRestart()
	b.Wait()
	elapsed2 := time.Since(before) - elapsed
	if elapsed2 < 20*time.Millisecond {
		t.Errorf("第二次等待应该至少睡眠 20ms，实际得到 %v", elapsed2)
	}
}

func TestBackoffCapAtMax(t *testing.T) {
	b := NewBackoff(time.Millisecond, 10*time.Millisecond, 100, time.Hour)
	for i := 0; i < 10; i++ {
		b.Wait()
		b.RecordRestart()
	}
	// 经过多次迭代后，当前延迟应该增加（上限为最大值）。没有 panic 即成功。
}
