"""Sözleşme sürüm 2: profiller, telefon alanı, otomatik başlama."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

import source
import textproc
from conftest import FakeClient
from main import Engine, create_app
from settings import Settings
from translate import Translator

EVIL = {"Origin": "https://kotu.example"}


def test_v1_ayarlari_varsayilan_profile_tasinir(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({
        "region": {"top": 0.6, "bottom": 0.9, "left": 0.1, "right": 0.9}, "glossary": {"cop": "aynasız"},
        "style": {"name_colors": {"Lucia": "#ff00aa"}}, "game_name": "Eski"}))
    s = Settings(tmp_path)
    p = s.profiles()
    assert p["active"] == "Varsayılan" and set(p["profiles"]) == {"Varsayılan", "GTA 6"}
    v = p["profiles"]["Varsayılan"]
    assert v["region"]["top"] == 0.6 and v["glossary"] == {"cop": "aynasız"} and v["game_name"] == "Eski"
    assert v["phone_region"] is None
    g = p["profiles"]["GTA 6"]
    assert g["region"] == {"top": .72, "bottom": .95, "left": .22, "right": .78}
    assert g["name_colors"]["lucia"] == "#FF8FAB" and g["default_name_color"] == "#F5B83D"
    s.activate("GTA 6")
    assert Settings(tmp_path)["region"]["top"] == 0.72  # etkin profil kalıcı


def test_profil_uclari_ve_stil_yayini(tmp_path):
    eng = Engine(tmp_path, ocr=object())
    with TestClient(create_app(eng)) as c:
        with c.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "style"
            ws.receive_json()  # status
            r = c.put("/api/profiles/Oyun", json={"region": {"top": .5, "bottom": .6, "left": .1, "right": .9},
                                                 "phone_region": {"top": .1, "bottom": .4, "left": .6, "right": .95},
                                                 "name_colors": {"Jason": "#00ff00"}})
            assert r.status_code == 200
            assert r.json()["profiles"]["Oyun"]["name_colors"] == {"jason": "#00FF00"}
            assert c.post("/api/profiles/Oyun/activate").status_code == 200
            st = ws.receive_json()
            assert st["type"] == "style" and st["name_colors"] == {"jason": "#00FF00"} and "default_name_color" in st
            s = c.get("/api/settings").json()
            assert s["region"]["top"] == .5 and s["phone_region"]["left"] == .6 and s["active_profile"] == "Oyun"
            # genel ayar kaydı isim renklerini ezmez (profil sahibi)
            c.put("/api/settings", json={"style": {"font_size": 50, "name_colors": {}}})
            assert c.get("/api/settings").json()["style"]["name_colors"] == {"jason": "#00FF00"}
        assert c.put("/api/profiles/Oyun", json={"region": {"top": .9, "bottom": .1}}).status_code == 400
        assert c.put("/api/profiles/Oyun", json={"name_colors": {"a": "red"}}).status_code == 400
        assert c.post("/api/profiles/Yok/activate").status_code == 404
        for m, u in (("put", "/api/profiles/X"), ("delete", "/api/profiles/Oyun"), ("post", "/api/profiles/Oyun/activate")):
            kw = {"json": {}} if m == "put" else {}
            assert getattr(c, m)(u, headers=EVIL, **kw).status_code == 403, u
        assert c.delete("/api/profiles/Oyun").status_code == 200
        p = c.get("/api/profiles").json()
        assert "Oyun" not in p["profiles"] and p["active"] in p["profiles"]
        assert c.delete("/api/profiles/GTA 6").status_code == 200
        assert c.delete("/api/profiles/Varsayılan").status_code == 400  # son profil


def test_test_sub_alani(tmp_path):
    with TestClient(create_app(Engine(tmp_path, ocr=object()))) as c:
        h = {"Origin": "http://testserver"}
        assert c.post("/api/test-sub", headers=h).json()["area"] == "main"
        assert c.post("/api/test-sub", json={"area": "phone"}, headers=h).json()["area"] == "phone"


def test_telefon_stabilizer_satir_satir():
    # v5'te PhoneTracker: balon başına key, cover + bir kez sub, kaybolunca key'li clear ve alan boşalınca clear
    st = textproc.PhoneTracker(500)
    a = ("Where are you?", [(10, 20, "Where are you?", 1.0, (0, 0, 100, 20))])
    b = ("On my way", [(40, 20, "On my way", 1.0, (0, 30, 100, 50))])
    out = []
    frames = [[a]] * 3 + [[a, b]] * 3 + [[]] * 3
    for i, f in enumerate(frames):
        out += [(e[0], e[1], e[2]) for e in st.feed(f, i * 0.25)]
    assert out == [("cover", "Where are you?", 1), ("sub", "Where are you?", 1), ("cover", "On my way", 2),
                   ("sub", "On my way", 2), ("clear", None, 1), ("clear", None, 2), ("clear", None, None)]
    # telefon yeniden açılınca eski mesaj yeni key'le yeniden yamalanır ve çevrilir (önbellekten)
    assert [e[:3] for e in st.feed([a], 10) + st.feed([a], 11)] == [("cover", "Where are you?", 3),
                                                                      ("sub", "Where are you?", 3)]


def test_telefon_mesaji_ana_altyaziyi_bozmaz(tmp_path):
    fc = FakeClient(lambda kw: "Neredesin?" if "Where" in kw["messages"][0]["content"] else "Alo?")
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Translator(s, c, l, client_factory=lambda k: fc), ocr=object())
    eng.settings.update({"anthropic_api_key": "sk-ant-test-1234"})
    sent = []

    async def bc(m):
        sent.append(m)
    eng.broadcast = bc
    asyncio.run(eng.handle([("sub", "Hello?"), ("sub", "Where are you?", "phone"), ("clear", None, "phone")]))
    assert [(m["type"], m.get("area")) for m in sent] == [("sub", "main"), ("sub", "phone"), ("clear", "phone")]
    assert eng.last_sub["src"] == "Hello?" and sent[1]["tr"] == "Neredesin?"
    assert [e["area"] for e in eng.cache.history()] == ["phone", "main"]


@pytest.fixture
def auto_eng(tmp_path, monkeypatch):
    eng = Engine(tmp_path, ocr=object())
    (tmp_path / "regist.json").write_text("{}")
    calls, ps5 = [], {"state": "ready"}
    monkeypatch.setattr(source, "discover", lambda host, timeout=2: [ps5] if ps5["state"] else [])
    alive = {"v": False}
    monkeypatch.setattr(eng, "running", lambda: alive["v"])

    def start(spec, auto=False):
        calls.append(("start", auto))
        eng.auto_running, alive["v"] = auto, True

    def stop(manual=False, detail=""):
        calls.append(("stop", manual))
        eng.auto_suspended |= manual
        eng.auto_running, alive["v"] = False, False
        return True
    monkeypatch.setattr(eng, "start", start)
    monkeypatch.setattr(eng, "stop", stop)
    return eng, calls, ps5


def test_otomatik_baslama_kurallari(auto_eng, monkeypatch):
    eng, calls, ps5 = auto_eng
    tick = lambda: asyncio.run(eng.auto_tick())  # noqa: E731
    tick()
    assert calls == [] and eng.state()["auto_wait"] == "tv"  # TV yokken PS5 yoklanmaz
    eng.tv_socks.add("tv1")
    assert eng.state()["auto_wait"] == "ps5"
    tick()
    assert calls == [("start", True)] and eng.state()["auto_wait"] is None and eng.state()["ps5_ready"]
    ps5["state"] = "standby"
    tick()
    assert calls[-1] == ("stop", False)
    ps5["state"] = "ready"
    tick()
    assert calls[-1] == ("start", True)
    # elle Durdur: PS5 kapanıp açılana kadar askı
    eng.stop(manual=True)
    tick()
    assert calls[-1] == ("stop", True) and eng.state()["auto"] is False
    ps5["state"] = None
    tick()
    tick()  # iki kez bulunamadı = kapalı
    assert eng.auto_suspended is False
    ps5["state"] = "ready"
    tick()
    assert calls[-1] == ("start", True)
    # 60 sn TV yoksa durur
    eng.tv_socks.clear()
    tick()
    assert calls[-1] == ("start", True)
    eng.no_tv_since -= 61
    tick()
    assert calls[-1] == ("stop", False)
    # auto_start kapalıysa başlamaz
    eng.settings.update({"auto_start": False})
    eng.tv_socks.add("tv1")
    tick()
    assert calls[-1] == ("stop", False)


def test_ws_tv_sayaci(tmp_path):
    eng = Engine(tmp_path, ocr=object())
    with TestClient(create_app(eng)) as c:
        with c.websocket_connect("/ws") as ws:
            ws.send_json({"type": "hello", "client": "tv"})
            ws.send_text("bozuk")
            for _ in range(50):
                if c.get("/api/state").json()["tv_clients"] == 1:
                    break
            st = c.get("/api/state").json()
            assert st["tv_clients"] == 1 and st["auto"] is True
        assert c.get("/api/state").json()["tv_clients"] == 0


def test_otomatik_oturum_ps5_uyandirmaz(tmp_path, monkeypatch):
    statuses = []
    monkeypatch.setattr(source, "discover", lambda host, timeout=2: [{"state": "standby"}])
    monkeypatch.setattr(source.subprocess, "run", lambda *a, **k: pytest.fail("wake çağrıldı"))
    assert source._ensure_awake("h", "r", None, lambda s, d: statuses.append(d), allow_wake=False) is None  # oturum biter
    assert statuses == ["PS5 bekleme modunda"]



def _iou(a, b):
    ix = max(0, min(a["right"], b["right"]) - max(a["left"], b["left"]))
    iy = max(0, min(a["bottom"], b["bottom"]) - max(a["top"], b["top"]))
    ar = lambda r: (r["right"] - r["left"]) * (r["bottom"] - r["top"])  # noqa: E731
    return ix * iy / (ar(a) + ar(b) - ix * iy)


def test_kutu_ortu_ve_renkler(tmp_path):
    """Sözleşme v3: OCR kutusu tam kareye çevrilir; örtü zemin rengi, yazı beyaz, isim kendi renginde."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    from test_e2e import ocr
    bg = (40, 120, 200)  # RGB
    img = Image.new("RGB", (1280, 720), bg)
    d = ImageDraw.Draw(img)
    f = ImageFont.load_default(size=30)
    name, body = "LUCIA: ", "Hey, babe, what you doing?"
    x, y = 420, 600
    d.text((x, y), name, font=f, fill=(255, 143, 171), stroke_width=2, stroke_fill=(0, 0, 0))
    d.text((x + d.textlength(name, font=f), y), body, font=f, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    l, t, r, b = d.textbbox((x, y), name + body, font=f)
    truth = {"left": l / 1280, "top": t / 720, "right": r / 1280, "bottom": b / 720}
    frame = np.array(img)[:, :, ::-1].copy()
    eng = Engine(tmp_path, ocr=ocr())
    eng.settings["style"]["patch"] = "oyun"  # v9: ilk karede yama eski oyun-rengi yamasında; kutuda 2. karede (test_v9)
    per = [eng.process_frame(frame, i * 0.25) for i in range(6)]
    ev = sum(per, [])
    # v4: 1. karede yama (cover) ve hemen ardından (aynı karede) spekülatif çeviri, sonra kararlı altyazı aynı key ile
    assert [e[0] for e in ev] == ["cover", "spec", "sub"]
    assert [e[0] for e in per[0]] == ["cover", "spec"]
    cov = ev[0][3]
    (kind, text, area, geo, (first, stable)), = ev[2:]
    assert first == 0 and stable > first  # gecikme ölçümü: ilk görülme ve kabul kare zamanı
    assert cov["key"] == geo["key"] == 1 and cov["box"] == geo["box"] and len(cov["rows"]) == 1
    assert kind == "sub" and area == "main" and text.startswith("LUCIA")
    assert _iou(geo["box"], truth) >= 0.8, (geo["box"], truth)
    assert geo["cover"] == "#2878C8" and geo["lines"] == 1
    assert geo["text_color"] == "#FFFFFF" or sum(int(geo["text_color"][i:i + 2], 16) for i in (1, 3, 5)) > 700
    nc = [int(geo["name_color"][i:i + 2], 16) for i in (1, 3, 5)]
    assert abs(nc[0] - 255) < 30 and abs(nc[1] - 143) < 40 and abs(nc[2] - 171) < 40, geo["name_color"]
    assert 0.025 < geo["line_h"] < 0.07


def test_konusmaci_ocr_harf_hatasi():
    assert textproc.split_speaker("LUClA: Hey") == ("Lucia", "Hey")
    assert textproc.split_speaker("JASoN: Go") == ("Jason", "Go")
    assert textproc.split_speaker("Carl: hi") == ("Carl", "hi")
    assert textproc.split_speaker("iPhone: x") == (None, "iPhone: x")


def test_yerlesim_dogrulama(tmp_path):
    s = Settings(tmp_path)
    assert s["style"]["placement"] == "cover"
    s.update({"style": {"placement": "fixed"}})
    with pytest.raises(ValueError):
        s.update({"style": {"placement": "x"}})
    assert s["style"]["placement"] == "fixed"


def test_test_sub_kendiliginden_silinir(tmp_path, monkeypatch):
    import main
    monkeypatch.setattr(main, "TEST_SUB_S", 0.05)
    with TestClient(create_app(Engine(tmp_path, ocr=object()))) as c:
        with c.websocket_connect("/ws") as ws:
            ws.send_json({"type": "hello", "client": "tv"})
            while ws.receive_json()["type"] != "status":
                pass
            c.post("/api/test-sub", json={"area": "phone"}, headers={"Origin": "http://testserver"})
            assert ws.receive_json()["type"] == "sub"
            assert ws.receive_json() == {"type": "clear", "area": "phone"}  # deneme ekranda takılı kalmasın


def test_auto_tick_ip_degisince_yeniden_bulur(auto_eng, monkeypatch):
    eng, calls, ps5 = auto_eng
    eng.tv_socks.add("tv1")
    eng.settings.update({"ps5": {"host": "192.168.1.54"}})
    monkeypatch.setattr(source, "discover", lambda host, timeout=2: [{"state": "ready"}] if host == "192.168.1.59" else [])
    monkeypatch.setattr(source, "_relocate", lambda s, r, cb: "192.168.1.59")
    asyncio.run(eng.auto_tick())
    assert calls == [("start", True)]


def test_test_sub_zamanlayici_yeni_denemede_yenilenir(tmp_path, monkeypatch):
    import time
    import main
    monkeypatch.setattr(main, "TEST_SUB_S", 0.4)
    eng = Engine(tmp_path, ocr=object())
    sent = []

    async def bc(m):
        sent.append(m)
    eng.broadcast = bc
    h = {"Origin": "http://testserver"}
    with TestClient(create_app(eng)) as c:
        c.post("/api/test-sub", headers=h)
        time.sleep(0.25)
        c.post("/api/test-sub", headers=h)
        time.sleep(0.25)  # ilkinin süresi doldu, ikincinin dolmadı
        assert [m["type"] for m in sent] == ["sub", "sub"]
        time.sleep(0.4)
        assert [m["type"] for m in sent] == ["sub", "sub", "clear"]


def test_panel_dosyalari_surumlu(tmp_path):
    with TestClient(create_app(Engine(tmp_path, ocr=object()))) as c:
        r = c.get("/")
        assert r.headers["cache-control"] == "no-cache"
        assert 'js/panel.js?v=' in r.text and 'css/panel.css?v=' in r.text  # eski panel.js önbellekten gelmesin
