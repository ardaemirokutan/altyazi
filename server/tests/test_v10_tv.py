"""Sözleşme v10: TV kumandası yalnız tv_host IP'sinden şifresiz Başlat/Durdur; /api/state durum alanları."""
import pytest
from fastapi.testclient import TestClient

from main import Engine, create_app

TV, LAN, ORG = ("192.168.1.58", 5000), ("192.168.1.20", 5000), {"Origin": "http://testserver"}


@pytest.fixture
def app(tmp_path):
    return create_app(Engine(tmp_path))


def test_tv_ip_baslat_durdur_sifresiz_digerleri_degil(app):
    eng = app.state.engine
    eng.start = lambda spec, auto=False: None
    with TestClient(app, client=TV) as c:  # kumanda uygulamasının origin'i farklı
        r = c.post("/api/stop", headers={"Origin": "file://"})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"
        assert c.post("/api/start").status_code == 200
        assert c.post("/api/test-sub", headers=ORG).status_code == 401  # yalnız start/stop
        assert c.put("/api/settings", json={"wait_ms": 500}, headers=ORG).status_code == 401
    with TestClient(app, client=LAN) as c:
        assert c.post("/api/start", headers=ORG).status_code == 401
        assert c.post("/api/stop", headers=ORG).status_code == 401


def test_tv_host_ayari_ozel_ip_olmali(app):
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        assert c.put("/api/settings", json={"tv_host": "8.8.8.8"}, headers=ORG).status_code == 400
        assert c.put("/api/settings", json={"tv_host": "192.168.1.77"}, headers=ORG).status_code == 200
    with TestClient(app, client=TV) as c:  # eski IP artık yetkisiz
        assert c.post("/api/stop").status_code == 401


def test_state_durum_alanlari(app):
    s = TestClient(app, client=LAN).get("/api/state").json()
    assert {"profile", "game", "engine", "area", "running", "lat", "last_sub"} <= set(s)
    assert s["engine"] in ("claude", "local") and s["area"] is None


def test_tv_ip_kaynak_secemez_hep_ps5(app):
    eng = app.state.engine
    got = []
    eng.start = lambda spec, auto=False: got.append(spec)
    with TestClient(app, client=TV) as c:
        assert c.post("/api/start", json={"source": "video:x.mp4"}).status_code == 200
    assert got == ["ps5"]


def test_kaynak_kisiti_yalniz_sifresiz_istisnada(app):
    eng, ald = app.state.engine, []
    eng.start = lambda spec, auto=False: ald.append(spec)
    with TestClient(app, client=TV) as c:
        c.post("/api/start", json={"source": "video:x.mp4"})
        assert ald == ["ps5"]  # şifresiz TV: kaynak seçemez
        c.post("/api/auth/password", json={"password": "gizli-sifre"}, headers=ORG)  # girişli panel (aynı IP)
        assert c.post("/api/start", json={"source": "video:../x"}, headers=ORG).status_code == 400  # kaynak denetimi çalışıyor


def test_stop_durmadiysa_202(app):
    eng = app.state.engine
    eng.stop = lambda manual=False, detail="", end=True: False
    with TestClient(app, client=TV) as c:
        assert c.post("/api/stop").status_code == 202
    eng.stop = lambda manual=False, detail="", end=True: True
    with TestClient(app, client=TV) as c:
        assert c.post("/api/stop").status_code == 200
        assert c.get("/api/state").json()["running"] is False
