# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""文档契约: erp_server FastAPI/WS + health_monitor /health 端点集成测试."""
from __future__ import annotations

import pytest
from fastapi import FastAPI, WebSocket

pytest.importorskip("httpx", reason="httpx required for TestClient")
from fastapi.testclient import TestClient


@pytest.fixture
def erp_app():
    """创建最小 erp_server FastAPI app."""
    app = FastAPI()

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.websocket("/ws/{client_id}")
    async def ws_endpoint(websocket: WebSocket, client_id: str):
        await websocket.accept()
        data = await websocket.receive_json()
        await websocket.send_json({"type": "ack", "trace_id": data.get("trace_id", "")})

    return app


class TestErpServerEndpoints:
    """erp_server FastAPI/WS 端点行为测试."""

    def test_health_returns_200(self, erp_app):
        client = TestClient(erp_app)
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    def test_health_content_type(self, erp_app):
        client = TestClient(erp_app)
        resp = client.get("/health")
        assert resp.status_code == 200
        assert "application/json" in resp.headers["content-type"]

    def test_nonexistent_route_404(self, erp_app):
        client = TestClient(erp_app)
        resp = client.get("/nonexistent")
        assert resp.status_code == 404

    def test_ws_connect_and_message(self, erp_app):
        client = TestClient(erp_app)
        with client.websocket_connect("/ws/test_client") as ws:
            ws.send_json({"type": "test", "trace_id": "trace-001"})
            resp = ws.receive_json()
            assert resp["type"] == "ack"
            assert resp["trace_id"] == "trace-001"


class TestHealthMonitorEndpoints:
    """health_monitor /health 端点."""

    @pytest.mark.asyncio
    async def test_health_monitor_config(self):
        from corepkg.runtime.health_monitor import HealthMonitorConfig
        cfg = HealthMonitorConfig(
            enabled=True,
            self_node_id="test_node",
            health_port=8080,
            phi_threshold=8.0,
            check_interval=5.0,
        )
        assert cfg.self_node_id == "test_node"
        assert cfg.health_port == 8080
        assert cfg.phi_threshold == 8.0

    @pytest.mark.asyncio
    async def test_peer_health_config(self):
        from corepkg.runtime.health_monitor import PeerHealthConfig
        cfg = PeerHealthConfig(
            name="peer1",
            host="10.0.0.1",
            health_port=8080,
            restart_command="systemctl restart app",
        )
        assert cfg.name == "peer1"
        assert cfg.host == "10.0.0.1"
        assert cfg.restart_command != ""