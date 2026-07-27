// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
//go:build windows
// +build windows

package main

import (
	"log"
	"os"
	"os/exec"
	"syscall"
	"time"
)

// WindowsProcessManager 实现 Windows 平台的 ProcessManager。
type WindowsProcessManager struct {
	cmd *exec.Cmd // 进程命令
	pid int       // 进程 ID
}

func newProcessManager(command []string, workDir string) (ProcessManager, error) {
	cmd := exec.Command("cmd", "/c", joinArgs(command))
	if workDir != "" {
		cmd.Dir = workDir
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	cmd.SysProcAttr = &syscall.SysProcAttr{
		HideWindow: true, // 隐藏命令窗口
	}
	return &WindowsProcessManager{cmd: cmd, pid: 0}, nil
}

func (pm *WindowsProcessManager) Start() error {
	if err := pm.cmd.Start(); err != nil {
		return err
	}
	pm.pid = pm.cmd.Process.Pid
	log.Printf("[windows] started Python pid=%d", pm.pid)
	return nil
}

func (pm *WindowsProcessManager) IsRunning() bool {
	if pm.cmd == nil || pm.cmd.Process == nil {
		return false
	}
	err := pm.cmd.Process.Signal(syscall.Signal(0))
	return err == nil
}

func (pm *WindowsProcessManager) PID() int {
	return pm.pid
}

func (pm *WindowsProcessManager) Shutdown() error {
	return pm.ShutdownWithTimeout(30 * time.Second)
}

func (pm *WindowsProcessManager) ShutdownWithTimeout(timeout time.Duration) error {
	if pm.cmd == nil || pm.cmd.Process == nil {
		return nil
	}
	log.Printf("[windows] shutdown: sending SIGINT to pid=%d (timeout=%v)", pm.pid, timeout)
	// Windows 上使用 syscall.SIGINT（等同于 Ctrl+C），而非 os.Interrupt
	if err := pm.cmd.Process.Signal(syscall.SIGINT); err != nil {
		log.Printf("[windows] process already dead: %v", err)
		return nil
	}

	done := make(chan error, 1)
	go func() {
		done <- pm.cmd.Wait()
	}()

	select {
	case <-done:
		if pm.cmd.ProcessState != nil {
			log.Printf("[windows] Python exited with code=%d", pm.cmd.ProcessState.ExitCode())
		} else {
			log.Printf("[windows] Python exited")
		}
		return nil
	case <-time.After(timeout):
		log.Printf("[windows] Python did not exit in %v, killing", timeout)
		pm.cmd.Process.Kill()
		pm.cmd.Wait()
		if pm.cmd.ProcessState != nil {
			log.Printf("[windows] Python killed, exit code=%d", pm.cmd.ProcessState.ExitCode())
		}
		// 注意：Windows 上 Kill() 只终止 cmd.exe 进程，
		// 其子进程（如 Chromium）可能成为孤儿进程。
		// 如需完整清理，建议使用 Job Object：
		// 1. golang.org/x/sys/windows.CreateJobObject()
		// 2. AssignProcessToJobObject()
		// 3. SetInformationJobObject(JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
		return nil
	}
}
