// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

package main

import (
	"fmt"
	"strings"
	"time"
)

// ProcessManager 抽象平台特定的进程生命周期管理。
// Windows: 参见 process_windows.go
// Linux/macOS: 参见 process_linux.go
type ProcessManager interface {
	Start() error                            // 启动进程
	IsRunning() bool                         // 检查进程是否运行
	PID() int                                // 获取进程 ID
	Shutdown() error                         // 关闭进程（使用默认超时）
	ShutdownWithTimeout(time.Duration) error // 关闭进程（指定超时）
}

// NewProcessManager 创建平台特定的 ProcessManager。
// 在 process_windows.go 和 process_linux.go 中实现。
func NewProcessManager(command []string, workDir string) (ProcessManager, error) {
	if len(command) == 0 {
		return nil, fmt.Errorf("command cannot be empty")
	}
	// 委托给平台特定的构造函数。
	return newProcessManager(command, workDir)
}

// joinArgs 将命令切片连接成 Windows cmd /c 的转义字符串。
// 特殊字符会被转义：% -> %%, ^ -> ^^, 空格 -> "^ "
func joinArgs(args []string) string {
	if len(args) == 0 {
		return ""
	}
	result := args[0]
	for _, a := range args[1:] {
		// 转义 % (环境变量) 和 ^ (cmd 转义符)
		a = strings.ReplaceAll(a, "%", "%%")
		a = strings.ReplaceAll(a, "^", "^^")
		if containsShellMetachar(a) {
			// 空格等需要用 ^ 包裹
			result += " ^\"" + a + "^ \""
		} else {
			result += " " + a
		}
	}
	return result
}

func containsShellMetachar(s string) bool {
	// Windows cmd.exe 特殊字符:
	// % - 环境变量展开 (危险，必须转义)
	// & | > < ^ " - cmd.exe 元字符
	// 空格/Tab - 分隔参数
	for _, c := range s {
		if c == ' ' || c == '\t' || c == '&' || c == '|' || c == '>' || c == '<' || c == '"' || c == '%' || c == '^' {
			return true
		}
	}
	return false
}

// newProcessManager 在 process_windows.go 和 process_linux.go 中通过
// 构建标签实现。两个文件导出相同签名的函数，但行为因平台而异。
