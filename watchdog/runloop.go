// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

package main

import (
	"context"
	"log"
	"time"
)

// runLoop 是 watchdog 的主循环：启动 Python 进程 → 探测 → 死亡时重启 → 退避。
// 从 main_windows.go / main_linux.go 抽取，消除双平台复制。
func runLoop(ctx context.Context, cfg *ParsedConfig) {
	backoff := NewBackoff(
		cfg.BackoffInitial, cfg.BackoffMax,
		cfg.RestartBudget.MaxRestarts, cfg.RestartWindow,
	)

	for {
		pm, err := NewProcessManager(cfg.Python.Command, cfg.Python.WorkDir)
		if err != nil {
			log.Fatalf("create process manager: %v", err)
		}

		startTime := time.Now()
		if err := pm.Start(); err != nil {
			log.Fatalf("start python: %v", err)
		}

		log.Printf("[main] python process started, entering grace period (%v)", cfg.StartGrace)

		probe := NewProbe("127.0.0.1", cfg.Python.HealthPort, cfg.ProbeTimeout)
		dead := false
		failCount := 0

		// Grace period: during this time, probing starts but failures don't count
		graceDone := make(chan struct{})
		go func() {
			time.Sleep(cfg.StartGrace)
			close(graceDone)
		}()

		probeTicker := time.NewTicker(cfg.ProbeInterval)
		log.Printf("[main] starting probe loop (grace=%v)", cfg.StartGrace)
		for !dead {
			select {
			case <-ctx.Done():
				log.Printf("[main] context cancelled, shutting down gracefully")
				probeTicker.Stop()
				pm.ShutdownWithTimeout(cfg.ShutdownTimeout)
				log.Println("[main] watchdog exited cleanly")
				return
			case <-graceDone:
				failCount = 0   // 重置宽限期内的失败计数，只基于此后失败判定
				backoff.Reset() // grace period 结束，进程仍在运行，重置退避计数器
				log.Printf("[main] grace period ended, failures now count")
			case <-probeTicker.C:
				result, err := probe.CheckLive(ctx)
				if err != nil {
					failCount++
					log.Printf("[probe] live error: %v (count=%d)", err, failCount)
				} else if !result.Live {
					failCount++
					log.Printf("[probe] live failed (count=%d)", failCount)
				} else {
					if failCount > 0 {
						log.Printf("[probe] live recovered (was %d failures)", failCount)
					}
					failCount = 0
				}
				// Only mark dead after grace period AND threshold reached
				select {
				case <-graceDone:
					if failCount >= cfg.Probe.Threshold {
						log.Printf("[probe] threshold reached, marking dead pid=%d", pm.PID())
						dead = true
					}
				default:
					// Still in grace period, failures don't count
				}
			}
		}
		probeTicker.Stop()

		log.Printf("[main] python dead pid=%d uptime=%v", pm.PID(), time.Since(startTime))
		pm.ShutdownWithTimeout(cfg.ShutdownTimeout)

		if !backoff.RecordRestart() {
			log.Println("[main] restart budget exhausted, exiting")
			return
		}
		backoff.Wait()
	}
}