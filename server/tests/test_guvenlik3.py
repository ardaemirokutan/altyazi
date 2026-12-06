"""Üçüncü güvenlik incelemesi: WS "null" origin, dar CORS + şifresiz ayar görünümü, PS5 sahte SRCH yanıtı."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import source
from main import Engine, create_app

TV, LAN, ORG = ("192.168.1.58", 5000), ("192.168.1.20", 5000), {"Origin": "http://testserver"}


@pytest.fixture
def app(tmp_path):
    return create_app(Engine(tmp_path))


def test_ws_null_origin_yalniz_tv_ip_ya_da_girisli(app):
    with TestClient(app, client=LAN) as c:  # kötü site sandbox iframe ile "null" gönderir
        for o in ("null", "file://"):
            with pytest.raises(WebSocketDisconnect):
                with c.websocket_connect("/ws", headers={"Origin": o}) as ws:
                    ws.receive_json()
        assert c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG).status_code == 200
        with c.websocket_connect("/ws", headers={"Origin": "null"}) as ws:  # girişli oturum çerezi
            assert ws.receive_json()["type"] == "style"
    with TestClient(app, client=TV) as c:  # Tizen paketli uygulama
        for o in ("null", "file://"):
            with c.websocket_connect("/ws", headers={"Origin": o}) as ws:
                assert ws.receive_json()["type"] == "style"


def test_cors_yalniz_tv_ip(app):
    evil = {"Origin": "https://kotu.example"}
    with TestClient(app, client=LAN) as c:
        for p in ("/api/state", "/api/settings"):
            assert "access-control-allow-origin" not in c.get(p, headers=evil).headers, p
    with TestClient(app, client=TV) as c:
        for p in ("/api/state", "/api/settings"):
            assert c.get(p, headers={"Origin": "file://"}).headers["access-control-allow-origin"] == "*", p


def test_sifresiz_ayar_gorunumu_hassas_alan_yok(app):
    app.state.engine.settings.update({"notify": {"topic": "gizli-konu"}, "anthropic_api_key": "sk-ant-1234567890abcd"})
    with TestClient(app, client=LAN) as c:
        s = c.get("/api/settings").json()
        assert "notify" not in s and "anthropic_api_key" not in s
        assert "hdmi_input" in s["ps5"] and "style" in s  # TV'nin okuduğu alanlar
        c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)
        s = c.get("/api/settings").json()
        assert s["notify"]["topic"] == "gizli-konu" and s["anthropic_api_key"].endswith("abcd")


class MultiSock:
    def __init__(self, replies):
        self.replies, self.sent = list(replies), []

    def settimeout(self, t): pass
    def close(self): pass
    def sendto(self, data, addr): self.sent.append(addr)

    def recvfrom(self, n):
        if not self.replies:
            raise TimeoutError
        ip = self.replies.pop(0)
        return (b"HTTP/1.1 620 Server Standby\nhost-id:020000000001\nhost-type:PS5\n", (ip, 9302))


def test_scan_ayni_host_id_iki_ip_reddedilir(monkeypatch):
    monkeypatch.setattr(source.socket, "socket", lambda *a: MultiSock(["192.168.1.59", "192.168.1.66"]))
    assert source.scan_subnet("192.168.1.54", "02:00:00:00:00:01", wait=0.05) is None
    # aynı IP'nin tekrar yanıtı sahte sayılmaz
    monkeypatch.setattr(source.socket, "socket", lambda *a: MultiSock(["192.168.1.59", "192.168.1.59"]))
    assert source.scan_subnet("192.168.1.54", "02:00:00:00:00:01", wait=0.05) == "192.168.1.59"


def test_ws_null_origin_loopback_cerezsiz_reddedilir(app):
    # sunucudaki tarayıcıda kötü sayfa 127.0.0.1'e "null" ile bağlanamasın: loopback oturum sayılmaz
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        for o in ("null", "file://"):
            with pytest.raises(WebSocketDisconnect):
                with c.websocket_connect("/ws", headers={"Origin": o}) as ws:
                    ws.receive_json()
        with c.websocket_connect("/ws", headers={"Origin": "http://127.0.0.1:8090"}) as ws:  # panel kendi origin'iyle
            assert ws.receive_json()["type"] == "style"


def test_ayar_yaniti_onbelleklenmez(app):
    with TestClient(app, client=LAN) as c:
        assert c.get("/api/settings").headers.get("cache-control") == "no-store"
        c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)
        assert c.get("/api/settings").headers.get("cache-control") == "no-store"
