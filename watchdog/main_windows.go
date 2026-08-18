// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
//go:build windows
// +build windows

package main

import (
	"context"
	"log"
	"os"
	"os/signal"
	"syscall"
)

func main() {
	cfgPath := "configs/watchdog.json"
	if len(os.Args) > 2 && os.Args[1] == "-config" {
		cfgPath = os.Args[2]
	}

	cfg, err := LoadConfig(cfgPath)
	if err != nil {
		log.Fatalf("load config: %v", err)
	}

	go serveHealth()

	sigChan := make(chan os.Signal, 1)
	signal.Notify(sigChan, syscall.SIGINT, syscall.SIGTERM)

	ctx, cancel := context.WithCancel(context.Background())
	go func() {
		<-sigChan
		cancel()
	}()

	log.Printf("watchdog starting | config=%s | python_port=%d", cfgPath, cfg.Python.HealthPort)
	runLoop(ctx, cfg)
}