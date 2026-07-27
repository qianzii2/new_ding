// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

package main

import (
	"encoding/json"
	"fmt"
	"os"
	"time"
)

// Config 包含所有 watchdog 配置。
type Config struct {
	Python        PythonConfig        `json:"python"`
	Probe         ProbeConfig         `json:"probe"`
	Backoff       BackoffConfig       `json:"backoff"`
	RestartBudget RestartBudgetConfig `json:"restart_budget"`
	Windows       PlatformConfig      `json:"windows"`
	Linux         PlatformConfig      `json:"linux"`
}

type PythonConfig struct {
	Command         []string `json:"command"`          // 启动命令
	WorkDir         string   `json:"work_dir"`         // 工作目录
	HealthPort      int      `json:"health_port"`      // 健康检查端口
	StartGrace      string   `json:"start_grace"`      // 启动宽限期
	ShutdownTimeout string   `json:"shutdown_timeout"` // 优雅关闭超时
}

type ProbeConfig struct {
	Interval  string `json:"interval"`  // 探测间隔
	Timeout   string `json:"timeout"`   // 探测超时
	Threshold int    `json:"threshold"` // 失败阈值
}

type BackoffConfig struct {
	Initial string `json:"initial"` // 初始延迟
	Max     string `json:"max"`     // 最大延迟
}

type RestartBudgetConfig struct {
	MaxRestarts int    `json:"max_restarts"` // 最大重启次数
	Window      string `json:"window"`       // 统计窗口
}

type PlatformConfig struct {
	Service ServiceConfig `json:"service"`
}

type ServiceConfig struct {
	Name        string `json:"name"`         // 服务名称
	DisplayName string `json:"display_name"` // 显示名称
	UnitPath    string `json:"unit_path"`    // 仅 Linux：服务单元路径
}

// ParsedConfig 包含从字符串解析的时间.Duration 值。
type ParsedConfig struct {
	Python          PythonConfig        `json:"python"`
	Probe           ProbeConfig         `json:"probe"`
	ProbeInterval   time.Duration       `json:"-"`
	ProbeTimeout    time.Duration       `json:"-"`
	StartGrace      time.Duration       `json:"-"`
	ShutdownTimeout time.Duration       `json:"-"`
	BackoffInitial  time.Duration       `json:"-"`
	BackoffMax      time.Duration       `json:"-"`
	RestartBudget   RestartBudgetConfig `json:"restart_budget"`
	RestartWindow   time.Duration       `json:"-"`
	WindowsService  ServiceConfig       `json:"windows_service"`
	LinuxService    ServiceConfig       `json:"linux_service"`
}

// LoadConfig 从 JSON 文件读取配置。
func LoadConfig(path string) (*ParsedConfig, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("read config %s: %w", path, err)
	}
	var cfg Config
	if err := json.Unmarshal(data, &cfg); err != nil {
		return nil, fmt.Errorf("parse config %s: %w", path, err)
	}
	return parseConfig(&cfg)
}

func parseConfig(cfg *Config) (*ParsedConfig, error) {
	interval, err := parseDuration(cfg.Probe.Interval, "probe.interval")
	if err != nil {
		return nil, err
	}
	timeout, err := parseDuration(cfg.Probe.Timeout, "probe.timeout")
	if err != nil {
		return nil, err
	}
	grace, err := parseDuration(cfg.Python.StartGrace, "python.start_grace")
	if err != nil {
		return nil, err
	}
	shutdownTimeout, err := parseDurationWithDefault(cfg.Python.ShutdownTimeout, "python.shutdown_timeout", 30*time.Second)
	if err != nil {
		return nil, err
	}
	initBackoff, err := parseDuration(cfg.Backoff.Initial, "backoff.initial")
	if err != nil {
		return nil, err
	}
	maxBackoff, err := parseDuration(cfg.Backoff.Max, "backoff.max")
	if err != nil {
		return nil, err
	}
	restartWindow, err := parseDuration(cfg.RestartBudget.Window, "restart_budget.window")
	if err != nil {
		return nil, err
	}

	// 验证数值字段
	if cfg.Probe.Threshold <= 0 {
		return nil, fmt.Errorf("probe.threshold must be positive, got %d", cfg.Probe.Threshold)
	}
	if cfg.RestartBudget.MaxRestarts < 0 {
		return nil, fmt.Errorf("restart_budget.max_restarts must be non-negative, got %d", cfg.RestartBudget.MaxRestarts)
	}

	// 验证时间字段
	if interval <= 0 {
		return nil, fmt.Errorf("probe.interval must be positive, got %v", interval)
	}
	if timeout <= 0 {
		return nil, fmt.Errorf("probe.timeout must be positive, got %v", timeout)
	}
	if shutdownTimeout <= 0 {
		return nil, fmt.Errorf("python.shutdown_timeout must be positive, got %v", shutdownTimeout)
	}
	if initBackoff <= 0 {
		return nil, fmt.Errorf("backoff.initial must be positive, got %v", initBackoff)
	}
	if maxBackoff <= 0 {
		return nil, fmt.Errorf("backoff.max must be positive, got %v", maxBackoff)
	}
	if initBackoff > maxBackoff {
		return nil, fmt.Errorf("backoff.initial (%v) must not exceed backoff.max (%v)", initBackoff, maxBackoff)
	}
	if grace <= 0 {
		return nil, fmt.Errorf("python.start_grace must be positive, got %v", grace)
	}

	return &ParsedConfig{
		Python:          cfg.Python,
		Probe:           cfg.Probe,
		ProbeInterval:   interval,
		ProbeTimeout:    timeout,
		StartGrace:      grace,
		ShutdownTimeout: shutdownTimeout,
		BackoffInitial:  initBackoff,
		BackoffMax:      maxBackoff,
		RestartBudget:   cfg.RestartBudget,
		RestartWindow:   restartWindow,
		WindowsService:  cfg.Windows.Service,
		LinuxService:    cfg.Linux.Service,
	}, nil
}

func parseDuration(s string, field string) (time.Duration, error) {
	if s == "" {
		return 0, fmt.Errorf("%s: duration is required", field)
	}
	d, err := time.ParseDuration(s)
	if err != nil {
		return 0, fmt.Errorf("%s: invalid duration %q: %w", field, s, err)
	}
	return d, nil
}

// parseDurationWithDefault 与 parseDuration 类似，但允许指定默认值。
// 当 s 为空时返回默认值而非错误。
func parseDurationWithDefault(s string, field string, defaultVal time.Duration) (time.Duration, error) {
	if s == "" {
		return defaultVal, nil
	}
	d, err := time.ParseDuration(s)
	if err != nil {
		return 0, fmt.Errorf("%s: invalid duration %q: %w", field, s, err)
	}
	return d, nil
}
