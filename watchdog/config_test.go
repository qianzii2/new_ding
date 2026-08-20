package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func writeTempConfig(t *testing.T, cfg Config) string {
	t.Helper()
	dir := t.TempDir()
	path := filepath.Join(dir, "watchdog.json")
	data, err := json.Marshal(cfg)
	if err != nil {
		t.Fatalf("marshal config: %v", err)
	}
	if err := os.WriteFile(path, data, 0644); err != nil {
		t.Fatalf("write config: %v", err)
	}
	return path
}

func TestLoadConfigValid(t *testing.T) {
	cfg := Config{
		Python: PythonConfig{
			Command:    []string{"python", "main.py"},
			WorkDir:    ".",
			HealthPort: 8081,
			StartGrace: "10s",
			ShutdownTimeout: "30s",
		},
		Probe: ProbeConfig{
			Interval:  "5s",
			Timeout:   "3s",
			Threshold: 3,
		},
		Backoff: BackoffConfig{
			Initial: "1s",
			Max:     "60s",
		},
		RestartBudget: RestartBudgetConfig{
			MaxRestarts: 3,
			Window:      "5m",
		},
	}

	path := writeTempConfig(t, cfg)
	parsed, err := LoadConfig(path)
	if err != nil {
		t.Fatalf("LoadConfig: %v", err)
	}

	if parsed.Python.HealthPort != 8081 {
		t.Errorf("expected HealthPort=8081, got %d", parsed.Python.HealthPort)
	}
	if parsed.Probe.Threshold != 3 {
		t.Errorf("expected Threshold=3, got %d", parsed.Probe.Threshold)
	}
	if parsed.ProbeInterval != 5*1000000000 { // 5s in ns
		t.Errorf("expected ProbeInterval=5s, got %v", parsed.ProbeInterval)
	}
	if parsed.RestartBudget.MaxRestarts != 3 {
		t.Errorf("expected MaxRestarts=3, got %d", parsed.RestartBudget.MaxRestarts)
	}
}

func TestLoadConfigProbeThresholdMustBePositive(t *testing.T) {
	cfg := Config{
		Python: PythonConfig{
			Command:    []string{"python"},
			WorkDir:    ".",
			HealthPort: 8081,
			StartGrace: "10s",
		},
		Probe: ProbeConfig{
			Interval:  "5s",
			Timeout:   "3s",
			Threshold: 0,
		},
		Backoff: BackoffConfig{
			Initial: "1s",
			Max:     "60s",
		},
		RestartBudget: RestartBudgetConfig{
			MaxRestarts: 3,
			Window:      "5m",
		},
	}

	path := writeTempConfig(t, cfg)
	_, err := LoadConfig(path)
	if err == nil {
		t.Fatal("expected error for threshold=0")
	}
}

func TestLoadConfigBackoffInitialMustNotExceedMax(t *testing.T) {
	cfg := Config{
		Python: PythonConfig{
			Command:    []string{"python"},
			WorkDir:    ".",
			HealthPort: 8081,
			StartGrace: "10s",
		},
		Probe: ProbeConfig{
			Interval:  "5s",
			Timeout:   "3s",
			Threshold: 3,
		},
		Backoff: BackoffConfig{
			Initial: "120s",
			Max:     "60s",
		},
		RestartBudget: RestartBudgetConfig{
			MaxRestarts: 3,
			Window:      "5m",
		},
	}

	path := writeTempConfig(t, cfg)
	_, err := LoadConfig(path)
	if err == nil {
		t.Fatal("expected error for initial > max")
	}
}

func TestLoadConfigFileNotFound(t *testing.T) {
	_, err := LoadConfig("/nonexistent/path/config.json")
	if err == nil {
		t.Fatal("expected error for nonexistent file")
	}
}

func TestLoadConfigInvalidJSON(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "bad.json")
	os.WriteFile(path, []byte("not json"), 0644)
	_, err := LoadConfig(path)
	if err == nil {
		t.Fatal("expected error for invalid JSON")
	}
}