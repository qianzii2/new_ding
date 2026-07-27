// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

package main

import (
	"encoding/json"
	"log"
	"net/http"
)

const healthPort = 8080 // watchdog 自身的健康检查端口，独立于 Python 应用

// serveHealth 启动 watchdog 内部健康检查 HTTP 服务器。
// 此端点由 NSSM (Windows) / systemd (Linux) 用于进程健康检查。
// 它独立于 Python 应用的 /health 端点。
func serveHealth() {
	mux := http.NewServeMux()
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/" || r.URL.Path == "/health" || r.URL.Path == "/health/" {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusOK)
			json.NewEncoder(w).Encode(map[string]string{"status": "ok"})
		} else {
			http.NotFound(w, r)
		}
	})
	log.Printf("[health] watchdog health server listening on :%d", healthPort)
	if err := http.ListenAndServe("", mux); err != nil {
		log.Printf("[health] server error: %v", err)
	}
}
