"""Ev ağından yazma uçları panel şifresi ister; TV'nin okuduğu uçlar ve 127.0.0.1 şifresiz."""
import time

import pytest
from fastapi.testclient import TestClient

import main
from main import Engine, create_app

LAN, ORG = ("192.168.1.20", 5000), {"Origin": "http://testserver"}


@pytest.fixture
def app(tmp_path):
    return create_app(Engine(tmp_path))


def test_lan_sifresiz_yazamaz_tv_uclari_acik(app):
    with TestClient(app, client=LAN) as c:
        assert c.get("/api/auth").json() == {"ok": False, "set": False}
        assert c.post("/api/test-sub", headers=ORG).status_code == 401
        assert c.put("/api/settings", json={"wait_ms": 500}, headers=ORG).status_code == 401
        assert c.post("/api/stop", headers=ORG).status_code == 401
        assert c.post("/api/ps5/register", json={}, headers=ORG).status_code == 401
        assert c.put("/api/history/1", json={"tr": "x"}, headers=ORG).status_code == 401  # renk/sözlük dalından gelen düzeltme ucu
        assert c.get("/api/settings").status_code == 200
        assert c.get("/api/frame.jpg").status_code == 404  # kare yok, ama şifre de istemedi
        with c.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "style"
            ws.send_json({"type": "hello", "client": "tv"})


def test_ilk_kurulum_giris_ve_yanlis_sifre(app, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "AUTH_FAIL_S", 0.2)
    with TestClient(app, client=LAN) as c:
        assert c.post("/api/auth/password", json={"password": "kisa"}, headers=ORG).status_code == 400
        r = c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)
        cookie = r.headers["set-cookie"].lower()
        assert r.status_code == 200 and "httponly" in cookie and "samesite=strict" in cookie
        assert "gizli-sifre" not in (tmp_path / "panel_auth.json").read_text()
        assert c.post("/api/test-sub", headers=ORG).status_code == 200
    with TestClient(app, client=LAN) as c:  # yeni istemci, çerez yok
        assert c.post("/api/auth/password", json={"password": "baskasi1"}, headers=ORG).status_code == 401
        assert c.post("/api/auth/login", json={"password": "yanlis-1"}, headers=ORG).status_code == 401
        r = c.post("/api/auth/login", json={"password": "yanlis-2"}, headers=ORG)  # kilitli: scrypt'e girmeden 429
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
        assert c.post("/api/auth/login", json={"password": "gizli-sifre"}, headers=ORG).status_code == 429
        time.sleep(0.25)
        assert c.post("/api/test-sub", headers=ORG).status_code == 401
        assert c.post("/api/auth/login", json={"password": "gizli-sifre"}, headers=ORG).status_code == 200
        assert c.post("/api/test-sub", headers=ORG).status_code == 200
        assert c.get("/api/auth").json() == {"ok": True, "set": True}


def test_yerel_sifresiz_xff_gecmez(app):
    with TestClient(app, client=("127.0.0.1", 40000)) as c:
        assert c.post("/api/test-sub", headers=ORG).status_code == 200
        assert c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG).status_code == 200
        assert c.post("/api/test-sub", headers=ORG).status_code == 200
    with TestClient(app, client=LAN) as c:  # başlığa güvenilmez, yalnız soket adresi
        assert c.post("/api/test-sub", headers={**ORG, "X-Forwarded-For": "127.0.0.1"}).status_code == 401


def test_oturum_suresi_sunucuda_dolar(app):
    with TestClient(app, client=LAN) as c:
        c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)
        assert c.post("/api/test-sub", headers=ORG).status_code == 200
        for t in app.state.auth.tokens:  # çerez hâlâ gönderiliyor ama sunucu süresi bitmiş
            app.state.auth.tokens[t] = time.time() - 1
        assert c.post("/api/test-sub", headers=ORG).status_code == 401


def test_deneme_yazisi_suresi_canli_altyaziyi_silmez(app, monkeypatch):
    monkeypatch.setattr(main, "TEST_SUB_S", 0.1)
    eng, sent = app.state.engine, []

    async def rec(m):
        sent.append(m)
    eng.broadcast = rec
    with TestClient(app, client=("127.0.0.1", 40000)) as c:
        c.post("/api/test-sub", headers=ORG)
        time.sleep(0.4)
        assert {"type": "clear", "area": "main"} in sent  # canlı yokken süre dolunca silinir
        sent.clear()
        eng.last_sub = {"type": "sub", "tr": "canlı"}
        c.post("/api/test-sub", headers=ORG)
        time.sleep(0.4)
        assert not [m for m in sent if m["type"] == "clear"]


def test_baska_ip_yuzunden_mesru_giris_beklemez(app, monkeypatch):
    monkeypatch.setattr(main, "AUTH_FAIL_S", 0.5)
    with TestClient(app, client=LAN) as c:
        c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)
    with TestClient(app, client=("192.168.1.99", 1)) as sald:
        for _ in range(3):
            sald.post("/api/auth/login", json={"password": "yanlis-x"}, headers=ORG)
    with TestClient(app, client=LAN) as c:  # saldırgan 3 kez yanlış yaptı; bu IP temiz
        t = time.monotonic()
        assert c.post("/api/auth/login", json={"password": "gizli-sifre"}, headers=ORG).status_code == 200
        assert time.monotonic() - t < 0.4


def test_sayac_sinirli_ve_basarili_giris_sifirlar(app, monkeypatch):
    monkeypatch.setattr(main, "AUTH_FAIL_S", 0.0)
    monkeypatch.setattr(main, "AUTH_FAIL_IPS", 3)
    with TestClient(app, client=LAN) as c:
        c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)
    for i in range(6):
        with TestClient(app, client=(f"10.0.0.{i}", 1)) as c:
            c.post("/api/auth/login", json={"password": "yanlis-x"}, headers=ORG)
    assert len(app.state.auth.fails) <= 3
    with TestClient(app, client=("10.0.0.1", 1)) as c:
        c.post("/api/auth/login", json={"password": "gizli-sifre"}, headers=ORG)
    assert "10.0.0.1" not in app.state.auth.fails


def test_paralel_yanlis_istekten_yalniz_biri_scrypte_girer(app, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    with TestClient(app, client=LAN) as c:
        c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)
        sayac, asil = [], app.state.auth.check

        def check(pw):
            sayac.append(pw)
            time.sleep(0.2)  # istekler üst üste binsin
            return asil(pw)
        monkeypatch.setattr(app.state.auth, "check", check)
        with ThreadPoolExecutor(5) as ex:
            kodlar = list(ex.map(lambda i: c.post("/api/auth/login", json={"password": f"yanlis-{i}"}, headers=ORG).status_code, range(5)))
        assert sorted(kodlar) == [401, 429, 429, 429, 429] and len(sayac) == 1


def test_genel_esik_ip_degistirene_kisa_kilit(app, monkeypatch):
    monkeypatch.setattr(main, "AUTH_FAIL_S", 0.0)
    monkeypatch.setattr(main, "AUTH_GLOBAL_MAX", 3)
    monkeypatch.setattr(main, "AUTH_GLOBAL_LOCK_S", 0.3)
    with TestClient(app, client=LAN) as c:
        c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)
    for i in range(3):  # her seferinde başka IP: IP başına kilit tek başına yetmez
        with TestClient(app, client=(f"10.1.0.{i}", 1)) as c:
            assert c.post("/api/auth/login", json={"password": "yanlis-x"}, headers=ORG).status_code == 401
    with TestClient(app, client=("10.1.0.9", 1)) as c:
        assert c.post("/api/auth/login", json={"password": "gizli-sifre"}, headers=ORG).status_code == 429
        time.sleep(0.35)  # kilit kısa: meşru giriş çok beklemez
        assert c.post("/api/auth/login", json={"password": "gizli-sifre"}, headers=ORG).status_code == 200


def test_suresi_dolan_jetonlar_temizlenir(app):
    with TestClient(app, client=LAN) as c:
        c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)
        for t in app.state.auth.tokens:
            app.state.auth.tokens[t] = time.time() - 1
        c.post("/api/auth/login", json={"password": "gizli-sifre"}, headers=ORG)
        assert len(app.state.auth.tokens) == 1


def test_auth_govdesi_buyukse_reddedilir(app):
    with TestClient(app, client=LAN) as c:
        buyuk = '{"password": "' + "a" * 5000 + '"}'
        h = {**ORG, "Content-Type": "application/json"}
        assert c.post("/api/auth/login", content=buyuk, headers=h).status_code == 413
        assert c.post("/api/auth/password", content=buyuk, headers=h).status_code == 413
        assert c.post("/api/auth/password", content=iter([b'{"password": "', b"a" * 5000, b'"}']), headers=h).status_code == 413
        assert c.post("/api/auth/password", content="gecersiz", headers=h).status_code == 400
