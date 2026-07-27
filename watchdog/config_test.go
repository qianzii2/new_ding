// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

package main

import (
	"os"
	"testing"
	"time"
)

func TestNewProcessManagerEmptyCommand(t *testing.T) {
	_, err := NewProcessManager([]string{}, "")
	if err == nil {
		t.Error("空命令应该返回错误")
	}
}

func TestBackoffInitialValues(t *testing.T) {
	b := NewBackoff(1*time.Second, 60*time.Second, 3, 5*time.Minute)
	if b.Remaining() != 3 {
		t.Errorf("预期剩余 3 次，实际得到 %d", b.Remaining())
	}
	if b.BudgetExhausted() {
		t.Error("初始状态不应该耗尽")
	}
}

func TestJoinArgsWindows(t *testing.T) {
	// joinArgs 仅在 Windows 路径中使用。
	args := []string{"python", "main.py", "--config", "configs/app.yaml"}
	result := joinArgs(args)
	if result == "" {
		t.Error("joinArgs 不应该返回空字符串")
	}
	// 应该包含 python。
	if len(result) < 6 {
		t.Error("joinArgs 结果太短")
	}
}

func TestContainsShellMetachar(t *testing.T) {
	cases := []struct {
		s      string
		expect bool
	}{
		{"simple", false},
		{"with space", true},
		{"with\ttab", true},
		{"with&and", true},
		{"with|pipe", true},
		{"with>redirect", true},
		{"with<redirect", true},
		{"with\"quote", true},
		{"with%percent", true}, // 环境变量展开危险
		{"with^caret", true},   // cmd 转义符
	}
	for _, c := range cases {
		got := containsShellMetachar(c.s)
		if got != c.expect {
			t.Errorf("containsShellMetachar(%q) = %v, 期望 %v", c.s, got, c.expect)
		}
	}
}

func TestLoadConfigFileNotFound(t *testing.T) {
	_, err := LoadConfig("/nonexistent/path/config.yaml")
	if err == nil {
		t.Error("LoadConfig 对于缺失文件应该返回错误")
	}
}

func TestParseConfigDefaults(t *testing.T) {
	json := `{
  "python": {
    "command": ["python", "main.py"],
    "work_dir": ".",
    "health_port": 8081,
    "start_grace": "10s"
  },
  "probe": {
    "interval": "5s",
    "timeout": "3s",
    "threshold": 3
  },
  "backoff": {
    "initial": "1s",
    "max": "60s"
  },
  "restart_budget": {
    "max_restarts": 3,
    "window": "5m"
  },
  "windows": {
    "service": {
      "name": "test",
      "display_name": "Test"
    }
  },
  "linux": {
    "service": {
      "unit_path": "/etc/test.service"
    }
  }
}`
	tmp, err := os.CreateTemp("", "watchdog_test_*.json")
	if err != nil {
		t.Skip("无法创建临时文件")
	}
	defer os.Remove(tmp.Name())
	tmp.WriteString(json)
	tmp.Close()

	cfg, err := LoadConfig(tmp.Name())
	if err != nil {
		t.Fatalf("LoadConfig 失败: %v", err)
	}
	if cfg.Python.HealthPort != 8081 {
		t.Errorf("预期 health_port=8081，实际得到 %d", cfg.Python.HealthPort)
	}
	if cfg.Probe.Threshold != 3 {
		t.Errorf("预期 threshold=3，实际得到 %d", cfg.Probe.Threshold)
	}
	if cfg.ProbeInterval != 5*time.Second {
		t.Errorf("预期 interval=5s，实际得到 %v", cfg.ProbeInterval)
	}
	if cfg.BackoffInitial != time.Second {
		t.Errorf("预期 backoff initial=1s，实际得到 %v", cfg.BackoffInitial)
	}
	if cfg.WindowsService.Name != "test" {
		t.Errorf("预期 windows service name=test，实际得到 %s", cfg.WindowsService.Name)
	}
}
