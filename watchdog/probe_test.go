// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

package main

import (
	"context"
	"net"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func getPortFromListener(listener net.Listener) int {
	return listener.Addr().(*net.TCPAddr).Port
}

func TestProbeCheckLive(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/health/live" {
			w.WriteHeader(200)
			w.Write([]byte("OK"))
		} else {
			w.WriteHeader(503)
		}
	}))
	defer ts.Close()

	port := getPortFromListener(ts.Listener)
	probe := NewProbe("127.0.0.1", port, time.Second)
	ctx := context.Background()

	result, err := probe.CheckLive(ctx)
	if err != nil {
		t.Fatalf("CheckLive failed: %v", err)
	}
	if result == nil {
		t.Fatal("CheckLive returned nil result")
	}
	if !result.Live {
		t.Error("CheckLive should return Live=true for 200 response")
	}
	if result.Status != 200 {
		t.Errorf("expected status 200, got %d", result.Status)
	}
}

func TestProbeCheckReady(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/health/ready" {
			w.WriteHeader(200)
			w.Write([]byte("ready"))
		} else {
			w.WriteHeader(503)
		}
	}))
	defer ts.Close()

	port := getPortFromListener(ts.Listener)
	probe := NewProbe("127.0.0.1", port, time.Second)
	ctx := context.Background()

	result, err := probe.CheckReady(ctx)
	if err != nil {
		t.Fatalf("CheckReady failed: %v", err)
	}
	if result == nil {
		t.Fatal("CheckReady returned nil result")
	}
	if !result.Ready {
		t.Error("CheckReady should return Ready=true for 200 response")
	}
}

func TestProbeTimeout(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(5 * time.Second)
		w.WriteHeader(200)
	}))
	defer ts.Close()

	// 使用不存在的端口测试超时
	probe := NewProbe("127.0.0.1", 0, 50*time.Millisecond)
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()

	// timeout 错误应该返回非 nil error
	_, err := probe.CheckLive(ctx)
	if err == nil {
		t.Error("timeout 应该返回 error")
	}
}

func TestProbe503NotReady(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(503)
	}))
	defer ts.Close()

	port := getPortFromListener(ts.Listener)
	probe := NewProbe("127.0.0.1", port, time.Second)
	ctx := context.Background()

	result, err := probe.CheckReady(ctx)
	if err != nil {
		t.Fatalf("CheckReady should not return error for 503: %v", err)
	}
	if result == nil {
		t.Fatal("CheckReady should return result for 503")
	}
	if result.Ready {
		t.Error("CheckReady should return Ready=false for 503 response")
	}
}

func TestProbeClientTimeout(t *testing.T) {
	// 测试 HTTP 客户端超时
	// 使用一个会挂起连接的端口（如黑洞端口）
	// Windows 上可使用 NUL 设备或特殊端口
	probe := NewProbe("127.0.0.1", 9, 50*time.Millisecond) // 端口 9 通常被忽略
	ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	defer cancel()

	_, err := probe.CheckLive(ctx)
	// 超时应该返回 error
	if err == nil {
		t.Error("应该返回 timeout error")
	}
}

func TestProbeErrorTypeConnectionRefused(t *testing.T) {
	// 测试连接拒绝错误分类
	// 使用一个确定不会响应的端口
	probe := NewProbe("127.0.0.1", 65432, 100*time.Millisecond)
	ctx := context.Background()

	result, _ := probe.CheckLive(ctx)
	if result == nil {
		t.Fatal("result should not be nil")
	}
	// 连接拒绝应该被分类
	if result.Live {
		t.Error("connection refused should not be live")
	}
	// ErrorType 应该是非 None
	if result.ErrorType == ErrorTypeNone {
		t.Error("ErrorType should not be None for connection refused")
	}
}

func TestProbeConnectionRefused(t *testing.T) {
	// 使用一个确定不会响应的端口
	probe := NewProbe("127.0.0.1", 65432, 100*time.Millisecond)
	ctx := context.Background()

	// 连接拒绝时返回 error（修复后语义：请求失败返回 error）
	result, err := probe.CheckLive(ctx)
	if err == nil {
		t.Fatal("connection refused 应该返回 error")
	}
	if result == nil {
		t.Fatal("result 不应为 nil")
	}
	if result.Live {
		t.Error("connection refused 应该返回 Live=false")
	}
}
