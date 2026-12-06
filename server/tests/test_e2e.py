import time

import numpy as np

from conftest import FakeClient, subtitle_frame
from main import Engine, create_app
from ocr import Ocr, crop_region
from translate import Translator

REGION = {"top": 0.72, "bottom": 0.95, "left": 0.22, "right": 0.78}
_ocr = None


def ocr():
    global _ocr
    if _ocr is None:
        _ocr = Ocr()
    return _ocr


def test_gercek_ocr_ve_sure():
    eng = ocr()
    lines = ["We got to trust him. I mean,", "he swapped the plates on that Tulip for us."]
    frame = subtitle_frame(lines)
    got = [t for t, _ in eng.read(crop_region(frame, REGION))]
    assert got == lines
    ms = []
    for i in range(5):
        f = frame.copy()
        f[0, 0] = i  # bölge dışı değişiklik
        eng._prev = None  # önbelleği atla, gerçek OCR süresini ölç
        eng.read(crop_region(f, REGION))
        ms.append(eng.last_ms)
    print(f"\nOCR şerit süresi (ms): {[round(x) for x in ms]} ortanca {sorted(ms)[2]:.0f}")
    assert sorted(ms)[2] < 1000
    # bölge değişmediyse OCR tekrar çalışmaz
    t0 = time.perf_counter()
    eng.read(crop_region(frame, REGION))
    eng.read(crop_region(frame, REGION))
    assert (time.perf_counter() - t0) < 0.05


def test_bos_kare_metin_yok():
    assert ocr().read(crop_region(subtitle_frame([]), REGION)) == []


def test_boru_hatti_kareden_ceviriye(tmp_path):
    import asyncio
    fc = FakeClient(lambda kw: "Alo?" if "Hello?" in kw["messages"][0]["content"] else "Hey, bebeğim, ne yapıyorsun?")
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Translator(s, c, l, client_factory=lambda k: fc), ocr=ocr())
    eng.settings.update({"anthropic_api_key": "sk-ant-test-1234"})
    eng.settings.activate("GTA 6")  # Lucia'nın rengi tanımlı: otomatik renk "style" yayını araya girmesin
    sent = []

    async def fake_broadcast(msg):
        sent.append(msg)
    eng.broadcast = fake_broadcast
    # v4: cover modunda clear 800 ms sonra (5 boş kare = 1 sn)
    frames = [subtitle_frame(["LUCIA: Hey, babe, what you doing?"])] * 4 + [subtitle_frame([])] * 5 \
        + [subtitle_frame(["E07", "Hello?"])] * 4
    for i, f in enumerate(frames):
        asyncio.run(eng.handle(eng.process_frame(f, i * 0.25)))
    subs = [m for m in sent if m["type"] == "sub"]
    assert [(m["speaker"], m["src"], m["tr"]) for m in subs] == [
        ("Lucia", "Hey, babe, what you doing?", "Hey, bebeğim, ne yapıyorsun?"), (None, "Hello?", "Alo?")]
    # v4: her yeni metin önce yama (cover), kararlı olunca aynı key ile sub
    assert [m["type"] for m in sent] == ["cover", "sub", "clear", "cover", "sub"]
    assert [m["key"] for m in sent if m["type"] != "clear"] == [1, 1, 2, 2]
    assert len(fc.calls) == 2
    # ikinci istekte önceki satır bağlam olarak gider
    assert "Hey, babe" in fc.calls[1]["messages"][0]["content"]
    assert [e["src"] for e in eng.cache.history()] == ["Hello?", "Hey, babe, what you doing?"]


def test_api_ve_websocket(tmp_path):
    from fastapi.testclient import TestClient
    import cv2
    fc = FakeClient("Alo?")
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Translator(s, c, l, client_factory=lambda k: fc), ocr=ocr())
    with TestClient(create_app(eng)) as c:
        st = c.get("/api/state").json()
        assert st["state"] == "idle" and st["last_sub"] is None and "engine_ready" in st
        r = c.put("/api/settings", json={"anthropic_api_key": "sk-ant-api03-zzzzzzzz-9876", "style": {"font_size": 50}})
        assert r.json()["anthropic_api_key"] == "sk-...9876"
        assert c.put("/api/settings", json={"region": {"left": 0.9, "right": 0.1}}).status_code == 400
        assert c.get("/").status_code == 200
        assert c.get("/api/frame.jpg").status_code == 404
        with c.websocket_connect("/ws") as ws:
            ws.send_json({"type": "hello", "client": "tv"})
            assert ws.receive_json()["font_size"] == 50  # style
            assert ws.receive_json()["type"] == "status"
            assert c.post("/api/test-sub").json()["tr"]
            m = ws.receive_json()
            assert m["type"] == "sub" and m["speaker"] == "Lucia"
            c.post("/api/test-sub", json={"src": "Hi", "tr": "Selam"})
            assert ws.receive_json()["tr"] == "Selam"
            # klasor kaynağı: gerçek OCR -> çeviri -> ws
            d = tmp_path / "media" / "kareler"
            d.mkdir(parents=True)
            for i in range(6):
                cv2.imwrite(str(d / f"{i:03}.png"), subtitle_frame(["Hello?"]))
            c.post("/api/start", json={"source": "klasor:kareler"})
            got = None
            for _ in range(10):
                m = ws.receive_json()
                if m["type"] == "sub":
                    got = m
                    break
            assert got and got["src"] == "Hello?" and got["tr"] == "Alo?"
        c.post("/api/stop")
        assert c.get("/api/frame.jpg").headers["content-type"] == "image/jpeg"
        h = c.get("/api/history?limit=5").json()["entries"]
        assert h[0]["src"] == "Hello?" and set(h[0]) == {"id", "speaker", "src", "tr", "ts", "area"} and h[0]["area"] == "main"
        assert c.post("/api/start", json={"source": "kotu"}).status_code == 400


def test_panel_dosyalari(tmp_path):
    from fastapi.testclient import TestClient
    with TestClient(create_app(Engine(tmp_path, ocr=ocr()))) as c:
        assert c.get("/api/state").status_code == 200
        if (c.app.state.engine and (__import__("main").STATIC / "index.html").exists()):
            for p in ("/", "/css/panel.css", "/js/panel.js", "/static/js/panel.js"):
                assert c.get(p).status_code == 200, p
        assert c.get("/yok.txt").status_code == 404


def test_guvenlik_medya_yolu_origin_cors(tmp_path):
    from fastapi.testclient import TestClient
    (tmp_path / "media").mkdir()
    with TestClient(create_app(Engine(tmp_path, ocr=ocr()))) as c:
        for bad in ("video:/etc/passwd", "video:../settings.json", "klasor:/tmp", "video:"):
            assert c.post("/api/start", json={"source": bad}).status_code == 400, bad
        evil = {"Origin": "https://kotu.example"}
        assert c.post("/api/test-sub", headers=evil).status_code == 403
        assert c.put("/api/settings", json={"game_name": "x"}, headers=evil).status_code == 403
        assert c.post("/api/stop", headers=evil).status_code == 403
        assert c.post("/api/ps5/register", json={}, headers=evil).status_code == 403
        assert c.post("/api/test-sub", headers={"Origin": "http://testserver"}).status_code == 200
        r = c.get("/api/state", headers=evil)
        assert r.status_code == 200 and "access-control-allow-origin" not in r.headers  # CORS yalnız tv_host IP'sine
        pre = c.options("/api/settings", headers={**evil, "Access-Control-Request-Method": "PUT"})
        assert "access-control-allow-origin" not in pre.headers  # PUT için CORS izni yok
