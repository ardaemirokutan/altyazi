"""3. inceleme turu (Codex, Fable, Müfettiş) bulgularının motor düzeyi testleri. Ağa/API'ye istek yok."""
import asyncio
import threading
import time

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import main
import notify
import source
from main import Engine, create_app


def bekle(kosul, sure=10.0):
    son = time.monotonic() + sure
    while time.monotonic() < son:
        if kosul():
            return True
        time.sleep(0.02)
    return kosul()


def klasor(tmp_path, n=30):
    d = tmp_path / "kareler"
    d.mkdir()
    for i in range(n):
        cv2.imwrite(str(d / f"{i:03}.png"), np.zeros((72, 128, 3), np.uint8))
    return f"klasor:{d}"


class Ocr:
    def __init__(self, hata=lambda n: False, metin=""):
        self.n, self.hata, self.metin, self.rows = 0, hata, metin, []

    def read(self, img):
        self.n += 1
        if self.hata(self.n):
            raise RuntimeError("OCR bozuk")
        return [self.metin] if self.metin else []


class Ceviri:
    def __init__(self, sonuc=lambda src: (src.upper(), "sahte"), gecikme=lambda src: 0):
        self.sonuc, self.gecikme = sonuc, gecikme

    async def translate(self, src, context, wanted=None):
        await asyncio.sleep(self.gecikme(src))
        return self.sonuc(src)

    def prefetch(self, src, context):
        pass

    async def warm(self):
        pass

    def local_ok(self):
        return False


def motor(tmp_path, **kw):
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: kw.pop("ceviri", Ceviri()), ocr=kw.pop("ocr", Ocr()))
    sent = []
    eng.notifier._send = lambda *a: sent.append(a)
    eng.settings.update({"notify": {"enabled": True}})
    return eng, sent


def test_kalici_ocr_hatasi_otomatik_yeniden_baslatmada_sifirlanmaz(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "FRAME_FAIL_MAX", 3)
    eng, _ = motor(tmp_path, ocr=Ocr(hata=lambda n: True))
    spec = klasor(tmp_path)
    eng.start(spec)
    assert bekle(lambda: eng.status["state"] == "error")
    ilk = eng.notifier.problem_since
    assert ilk is not None
    eng.start(spec)  # auto_tick'in yaptığı: stop() 'idle' + yeni oturum 'streaming'
    assert bekle(lambda: eng.ocr.n >= 6 and eng.status["state"] == "error")
    assert eng.notifier.problem_since == ilk
    eng.notifier.problem_since -= notify.LONG_ERROR_S
    assert not eng.health()["ok"]
    eng.stop(manual=True)  # gerçek oturum sonu sorunu bitirir
    assert eng.notifier.problem_since is None


def test_tek_bozuk_kare_oturumu_oldurmez_ve_hata_sayacini_kapatir(tmp_path):
    eng, _ = motor(tmp_path, ocr=Ocr(hata=lambda n: n == 1))
    eng.notifier.on_status("error", "eski")
    eng.start(klasor(tmp_path))
    assert bekle(lambda: eng.ocr.n >= 4)
    assert eng.running() and eng.status["state"] == "streaming"
    assert eng.notifier.problem_since is None  # işlenen kare sorunu bitirdi
    eng.stop()


def test_olay_isleme_hatasi_loglanir(tmp_path, caplog):
    eng, _ = motor(tmp_path, ocr=Ocr(metin="Hello there."))

    def bozuk(*a, **k):
        raise OSError("disk dolu")
    eng.cache.add_history = bozuk
    with TestClient(create_app(eng)):
        eng.start(klasor(tmp_path))
        assert bekle(lambda: "olay işleme" in caplog.text), caplog.text
        eng.stop()
    assert "disk dolu" in caplog.text


def test_ceviri_ariza_serisi_health_ve_bildirim_sonra_detay_geri_gelir(tmp_path):
    ok = [False]
    eng, sent = motor(tmp_path, ceviri=Ceviri(lambda s: (s, "x") if ok[0] else (None, "none")))
    eng.set_status("streaming", "PS5 1.2.3.4 (h264)")
    for i in range(main.TR_FAIL_ALARM):
        asyncio.run(eng.handle([("sub", f"Line {i}.")]))
    assert eng.status["detail"] == main.TR_FAIL
    h = eng.health()
    assert not h["ok"] and h["translate_fail_streak"] == main.TR_FAIL_ALARM
    assert sent[-1][1] == "Altyazı: çeviri çalışmıyor"
    ok[0] = True
    asyncio.run(eng.handle([("sub", "Fine now.")]))
    assert eng.status["detail"] == "PS5 1.2.3.4 (h264)" and eng.health()["ok"]


def test_ret_ariza_sayilmaz(tmp_path):
    eng, _ = motor(tmp_path, ceviri=Ceviri(lambda s: (None, "refused")))
    eng.set_status("streaming", "PS5")
    for i in range(main.TR_FAIL_ALARM + 1):
        asyncio.run(eng.handle([("sub", f"Bad line {i}.")]))
    assert eng.translate_fails == 0 and eng.status["detail"] == "PS5"


def test_telefon_balonlari_kaynak_sirasiyla_yayinlanir(tmp_path):
    # eski balon ağdan yavaş, yeni balon önbellekten hemen döner: TV örtüşen eskiyi silmesin diye sıra korunur
    eng, _ = motor(tmp_path, ceviri=Ceviri(gecikme=lambda s: 0.2 if s == "Old msg." else 0))
    yayin = []

    async def kaydet(msg):
        yayin.append(msg.get("src"))
    eng.broadcast = kaydet

    async def senaryo():
        a = asyncio.ensure_future(eng.handle([("sub", "Old msg.", "phone", None)]))
        await asyncio.sleep(0.01)
        await asyncio.gather(a, eng.handle([("sub", "New msg.", "phone", None)]))
    asyncio.run(senaryo())
    assert yayin == ["Old msg.", "New msg."]


def test_eszamanli_start_tek_boru_hatti(tmp_path):
    eng, _ = motor(tmp_path)
    spec = klasor(tmp_path)
    ths = [threading.Thread(target=lambda: eng.start(spec)) for _ in range(20)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(30)
    canli = [t for t in threading.enumerate() if t.name.endswith("(_run)") and t.is_alive()]
    assert canli == [eng.thread]
    eng.stop()


def test_kareler_akarken_kesif_kacirmasi_oturumu_durdurmaz(tmp_path, monkeypatch):
    eng, _ = motor(tmp_path)
    monkeypatch.setattr(source, "discover", lambda host, timeout=2: [])
    durdu = []
    monkeypatch.setattr(eng, "stop", lambda *a: durdu.append(a))
    monkeypatch.setattr(eng, "running", lambda: True)
    eng.auto_running, eng.tv_socks = True, {object()}
    eng.last_frame_ts = time.time()
    for _ in range(3):
        asyncio.run(eng.auto_tick())
    assert durdu == []
    eng.last_frame_ts -= 10  # kare de yok: gerçekten kapalı
    asyncio.run(eng.auto_tick())
    assert durdu and durdu[0][1] == "Otomatik durdu: PS5 kapalı"


def test_akiyor_gorunup_kare_gelmiyorsa_health_503(tmp_path):
    eng, _ = motor(tmp_path)
    eng.set_status("streaming", "PS5")
    eng.last_frame_ts = time.time() - 20
    with TestClient(create_app(eng)) as c:
        assert c.get("/api/health").status_code == 503


def test_bosta_durdur_otomatigi_askiya_almaz_ve_discover_baska_siteden_tetiklenmez(tmp_path):
    eng, _ = motor(tmp_path)
    with TestClient(create_app(eng)) as c:
        c.post("/api/stop")
        assert eng.auto_suspended is False
        assert c.get("/api/ps5/discover", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
