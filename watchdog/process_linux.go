// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
//go:build linux
// +build linux

package main

import (
	"log"
	"os"
	"os/exec"
	"syscall"
	"time"
)

// LinuxProcessManager 实现 Linux 平台的 ProcessManager。
type LinuxProcessManager struct {
	cmd *exec.Cmd // 进程命令
	pid int       // 进程 ID
}

func newProcessManager(command []string, workDir string) (ProcessManager, error) {
	cmd := exec.Command(command[0], command[1:]...)
	if workDir != "" {
		cmd.Dir = workDir
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	cmd.SysProcAttr = &syscall.SysProcAttr{
		Setpgid: true, // 将 Python 放入独立的进程组
	}
	return &LinuxProcessManager{cmd: cmd, pid: 0}, nil
}

func (pm *LinuxProcessManager) Start() error {
	if err := pm.cmd.Start(); err != nil {
		return err
	}
	pm.pid = pm.cmd.Process.Pid
	log.Printf("[linux] started Python pid=%d", pm.pid)
	return nil
}

func (pm *LinuxProcessManager) IsRunning() bool {
	if pm.cmd == nil || pm.cmd.Process == nil {
		return false
	}
	err := pm.cmd.Process.Signal(syscall.Signal(0))
	return err == nil
}

func (pm *LinuxProcessManager) PID() int {
	return pm.pid
}

func (pm *LinuxProcessManager) Shutdown() error {
	return pm.ShutdownWithTimeout(30 * time.Second)
}

func (pm *LinuxProcessManager) ShutdownWithTimeout(timeout time.Duration) error {
	if pm.cmd == nil || pm.cmd.Process == nil {
		return nil
	}
	log.Printf("[linux] shutdown: sending SIGTERM to pid=%d (timeout=%v)", pm.pid, timeout)
	// 向进程组发送 SIGTERM，而非仅主进程
	// cmd.SysProcAttr.Setpgid=true 确保 Python 及其子进程在同一进程组
	if err := syscall.Kill(-pm.pid, syscall.SIGTERM); err != nil {
		log.Printf("[linux] SIGTERM failed (already dead?): %v", err)
	}

	done := make(chan error, 1)
	go func() {
		done <- pm.cmd.Wait()
	}()

	select {
	case <-done:
		if pm.cmd.ProcessState != nil {
			log.Printf("[linux] Python exited with code=%d", pm.cmd.ProcessState.ExitCode())
		} else {
			log.Printf("[linux] Python exited")
		}
	case <-time.After(timeout):
		log.Printf("[linux] Python did not exit in %v, sending SIGKILL to process group", timeout)
		// SIGKILL 也发给进程组，确保所有子进程被终止
		syscall.Kill(-pm.pid, syscall.SIGKILL)
		pm.cmd.Wait()
		if pm.cmd.ProcessState != nil {
			log.Printf("[linux] process group killed, Python exit code=%d", pm.cmd.ProcessState.ExitCode())
		}
	}
	return nil
}
