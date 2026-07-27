// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"strings"
	"syscall"
	"time"
)

// ErrorType 表示探测错误的类型。
type ErrorType string

const (
	ErrorTypeNone              ErrorType = ""
	ErrorTypeTimeout           ErrorType = "timeout"
	ErrorTypeConnectionRefused ErrorType = "connection_refused"
	ErrorTypeDNSError          ErrorType = "dns_error"
	ErrorTypeNetworkError      ErrorType = "network_error"
)

// ProbeResult 捕获单次健康探测的结果。
type ProbeResult struct {
	Live      bool      // 存活状态
	Ready     bool      // 就绪状态
	Body      string    // 响应体
	Status    int       // HTTP 状态码
	ErrorType ErrorType // 错误类型（如果有）
}

// Probe 对 Python 应用执行定期健康检查。
type Probe struct {
	host    string        // 主机地址
	port    int           // 端口
	timeout time.Duration // 超时时间
	client  *http.Client  // 复用的 HTTP 客户端
}

func NewProbe(host string, port int, timeout time.Duration) *Probe {
	return &Probe{
		host:    host,
		port:    port,
		timeout: timeout,
		client: &http.Client{
			Timeout: timeout,
			Transport: &http.Transport{
				DisableKeepAlives: false,
				MaxIdleConns:      10,
				IdleConnTimeout:   90 * time.Second,
			},
		},
	}
}

// CheckLive 检查 /health/live 端点。
func (p *Probe) CheckLive(ctx context.Context) (*ProbeResult, error) {
	return p.check(ctx, "/health/live")
}

// CheckReady 检查 /health/ready 端点。
func (p *Probe) CheckReady(ctx context.Context) (*ProbeResult, error) {
	return p.check(ctx, "/health/ready")
}

func (p *Probe) check(ctx context.Context, path string) (*ProbeResult, error) {
	url := fmt.Sprintf("http://%s:%d%s", p.host, p.port, path)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	resp, err := p.client.Do(req)
	if err != nil {
		return &ProbeResult{
			Live:      false,
			Ready:     false,
			Body:      err.Error(),
			ErrorType: classifyError(err),
		}, err
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 1024))
	bodyStr := strings.TrimSpace(string(body))
	return &ProbeResult{
		Live:   resp.StatusCode == 200,
		Ready:  resp.StatusCode == 200,
		Body:   bodyStr,
		Status: resp.StatusCode,
	}, nil
}

// classifyError 根据错误类型返回对应的 ErrorType。
// 使用 errors.As 和 errors.Is 进行类型检查，避免依赖脆弱的字符串匹配。
func classifyError(err error) ErrorType {
	// 检查是否是 net.Error
	var netErr net.Error
	if errors.As(err, &netErr) {
		if netErr.Timeout() {
			return ErrorTypeTimeout
		}
	}

	// 检查是否是 *net.OpError（包含更详细的错误信息）
	var opErr *net.OpError
	if errors.As(err, &opErr) {
		// opErr.Err 可能是 *os.SyscallError 或 syscall.Errno
		var syscallErr *os.SyscallError
		if errors.As(opErr.Err, &syscallErr) {
			// 检查是否是 ECONNREFUSED
			if errors.Is(syscallErr.Err, syscall.ECONNREFUSED) {
				return ErrorTypeConnectionRefused
			}
		}
		// 检查 opErr.Err 本身是否是 syscall.Errno
		var errno syscall.Errno
		if errors.As(opErr.Err, &errno) {
			if errno == syscall.ECONNREFUSED {
				return ErrorTypeConnectionRefused
			}
		}
	}

	// 兜底：字符串匹配（针对某些平台特定错误信息）
	errStr := err.Error()
	if strings.Contains(errStr, "connection refused") ||
		strings.Contains(errStr, "ECONNREFUSED") {
		return ErrorTypeConnectionRefused
	}
	if strings.Contains(errStr, "timeout") || strings.Contains(errStr, "i/o timeout") {
		return ErrorTypeTimeout
	}
	return ErrorTypeNetworkError
}
