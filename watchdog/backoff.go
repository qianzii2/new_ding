// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

package main

import (
	"fmt"
	"log"
	"time"
)

// Backoff 实现指数退避策略，包含重启预算。
type Backoff struct {
	initial     time.Duration // 初始延迟
	max         time.Duration // 最大延迟
	cur         time.Duration // 当前延迟
	restarts    int           // 当前窗口内重启次数
	maxStart    int           // 最大允许重启次数
	window      time.Duration // 统计窗口时长
	windowStart time.Time     // 窗口开始时间
}

// NewBackoff 创建一个新的 Backoff 实例。
func NewBackoff(initial, max time.Duration, maxRestarts int, window time.Duration) *Backoff {
	return &Backoff{
		initial:     initial,
		max:         max,
		cur:         initial,
		restarts:    0,
		maxStart:    maxRestarts,
		window:      window,
		windowStart: time.Now(),
	}
}

// RecordRestart 递增重启计数器。
// 如果在预算范围内返回 true，预算耗尽则返回 false。
func (b *Backoff) RecordRestart() bool {
	// 如果窗口已过期，重置计数器。
	if time.Since(b.windowStart) > b.window {
		b.restarts = 0
		b.windowStart = time.Now()
	}
	b.restarts++
	log.Printf("[backoff] restart #%d within %v window (budget=%d)",
		b.restarts, b.window, b.maxStart)
	if b.restarts > b.maxStart {
		log.Printf("[backoff] RESTART BUDGET EXHAUSTED: %d restarts in %v (max=%d)",
			b.restarts, b.window, b.maxStart)
		return false
	}
	// 双倍当前延迟，上限为最大值。
	b.cur = min(b.cur*2, b.max)
	return true
}

// Wait 等待当前退避延迟时间并返回持续时间。
// 同时为下一次设置双倍延迟。
func (b *Backoff) Wait() {
	d := b.cur
	log.Printf("[backoff] waiting %v before next restart", d)
	time.Sleep(d)
}

// BudgetExhausted 如果不允许更多重启则返回 true。
func (b *Backoff) BudgetExhausted() bool {
	return b.restarts > b.maxStart
}

// Remaining 返回当前窗口内剩余的重启次数。
func (b *Backoff) Remaining() int {
	return max(0, b.maxStart-b.restarts)
}

// String 实现 fmt.Stringer 接口，用于日志输出。
func (b *Backoff) String() string {
	return fmt.Sprintf("backoff(cur=%v, restarts=%d/%d, window=%v)",
		b.cur, b.restarts, b.maxStart, b.window)
}

// Reset 将退避重置为初始延迟。
// 成功启动后调用以清除重启计数器。
func (b *Backoff) Reset() {
	b.cur = b.initial
	b.restarts = 0
	b.windowStart = time.Now()
}
