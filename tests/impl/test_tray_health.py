"""托盘后台的健康端点经回环 Host 检查后才返回进程身份。"""
from __future__ import annotations

import json
import os
import re
from http.client import HTTPConnection

from conftest import serve_in_thread

from quota_dashboard.server import create_server


def test_health_identity_is_local_and_specific_to_the_running_service() -> None:
    with create_server(0) as first, create_server(0) as second, serve_in_thread(first), serve_in_thread(second):
        identities: list[str] = []
        for server in (first, second):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                connection.request("GET", "/api/health", headers={"Host": "external.example"})
                with connection.getresponse() as response:
                    assert response.status == 403
                    response.read()

                connection.request("GET", "/api/health")
                with connection.getresponse() as response:
                    assert response.status == 200
                    assert response.getheader("Cache-Control") == "no-store"
                    health = json.loads(response.read())
                    assert health["service"] == "quota-dashboard"
                    assert re.fullmatch(r"\d+\.\d+\.\d+", health["version"])
                    assert health["status"] == "ok"
                    assert health["port"] == server.server_port
                    assert health["pid"] == os.getpid()
                    assert isinstance(health["identity"], str) and health["identity"]
                    identities.append(health["identity"])
            finally:
                connection.close()

        assert identities[0] != identities[1]
