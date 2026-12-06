"""İkinci güvenlik taraması: Host listesi, dar CORS, WS Origin, ps5 ayar doğrulama."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from main import Engine, create_app, ws_origin_ok
from settings import Settings


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Engine(tmp_path))) as c:
        yield c


def test_host_listesi(client):
    assert client.get("/api/state", headers={"Host": "evil.com"}).status_code == 400
    for h in ("localhost:8090", "127.0.0.1", "192.168.1.56:8090", "altyazi.example.com"):
        assert client.get("/api/state", headers={"Host": h}).status_code == 200, h


def test_cors_yalniz_state_ve_settings(client, tmp_path):
    o = {"Origin": "file://"}
    with TestClient(create_app(Engine(tmp_path)), client=("192.168.1.58", 5000)) as tv:  # CORS yalnız tv_host IP'sine
        assert tv.get("/api/state", headers=o).headers["access-control-allow-origin"] == "*"
        assert tv.get("/api/settings", headers=o).headers["access-control-allow-origin"] == "*"
    for p in ("/api/state", "/api/settings"):
        assert "access-control-allow-origin" not in client.get(p, headers=o).headers, p
    for p in ("/api/history", "/api/frame.jpg", "/"):
        assert "access-control-allow-origin" not in client.get(p, headers=o).headers, p
    r = client.post("/api/test-sub", headers={"Origin": "http://testserver"})
    assert r.status_code == 200 and "access-control-allow-origin" not in r.headers


def test_sec_fetch_site_cross_site(client):
    assert client.post("/api/stop", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/stop", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200


def test_ws_origin(client, tmp_path):
    for ok in (None, "http://192.168.1.56:8090", "https://altyazi.example.com"):
        with client.websocket_connect("/ws", headers={"Origin": ok} if ok else {}) as ws:
            assert ws.receive_json()["type"] == "style"
    with TestClient(create_app(Engine(tmp_path)), client=("192.168.1.58", 5000)) as tv:  # null/file:// yalnız tv_host
        for ok in ("null", "file://"):
            with tv.websocket_connect("/ws", headers={"Origin": ok}) as ws:
                assert ws.receive_json()["type"] == "style"
    for bad in ("null", "file://"):  # loopback/yerel istemci oturumsuz kabul edilmez
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws", headers={"Origin": bad}) as ws:
                ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"Origin": "https://evil.com"}) as ws:
            ws.receive_json()
    assert not ws_origin_ok("http://localhost.evil.com", ["localhost"])


def test_ps5_ayar_dogrulama(tmp_path, client):
    s = Settings(tmp_path)
    for bad in ({"host": "8.8.8.8"}, {"host": "evil.com"}, {"host": "192.168.1.54; rm -rf /"},
                {"hdmi_input": "HDMI5"}, {"hdmi_input": "x"}):
        with pytest.raises(ValueError):
            s.update({"ps5": bad})
    assert s["ps5"]["host"] == "192.168.1.54"
    s.update({"ps5": {"host": "fd00::5", "hdmi_input": "HDMI3"}})
    assert s["ps5"] == {"host": "fd00::5", "hdmi_input": 3}
    s.update({"ps5": {"hdmi_input": 2, "host": ""}})
    assert s["ps5"] == {"host": "", "hdmi_input": 2}
    assert client.put("/api/settings", json={"ps5": {"host": "1.1.1.1"}}).status_code == 400
