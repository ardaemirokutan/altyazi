"""Codex incelemesi (P1/P2) düzeltmelerinin testleri."""
import asyncio
import subprocess
import threading
import time

import numpy as np
import pytest

import source
from conftest import FakeClient
from main import Engine
from ocr import Ocr
from settings import Settings
from translate import Cache, Translator


class FakeLocal:
    available = True

    def translate(self, text):
        return "yerel"


def test_onbellek_anahtari_satir_sonunu_korur():
    assert Cache.key("s", "m", "Now jump!\nLori!") != Cache.key("s", "m", "Now jump! Lori!")
    assert Cache.key("s", "m", "Now  jump!\nLori! ") == Cache.key("s", "m", "now jump!\nlori!")


def test_yerel_motor_yalniz_en_tr(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    s = Settings(tmp_path)
    t = Translator(s, Cache(tmp_path / "c.db"), FakeLocal())
    assert asyncio.run(t.translate("Hello?", [])) == ("yerel", "local")
    s.update({"target_lang": "es"})
    assert asyncio.run(t.translate("Hello again?", [])) == (None, "none")
    assert t.local_ok() is False


def test_kucuk_bolge_reddedilir(tmp_path):
    s = Settings(tmp_path)
    with pytest.raises(ValueError):
        s.update({"region": {"top": 0.5, "bottom": 0.501}})
    assert Ocr.read(Ocr.__new__(Ocr), np.zeros((3, 500, 3), np.uint8)) == []


def test_bozuk_video_hata_verir(tmp_path):
    bad = tmp_path / "bozuk.mp4"
    bad.write_bytes(b"bu bir video degil" * 100)
    with pytest.raises(RuntimeError, match="çözülemedi"):
        list(source.video_frames(str(bad), threading.Event(), realtime=False))


def _engine(tmp_path, reply="Çeviri"):
    fc = FakeClient(reply)
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Translator(s, c, l, client_factory=lambda k: fc), ocr=object())
    eng.settings.update({"anthropic_api_key": "sk-ant-test-1234"})
    sent = []

    async def bc(msg):
        sent.append(msg)
    eng.broadcast = bc
    return eng, fc, sent


def test_cevirisiz_yeni_satir_oncekini_temizler(tmp_path):
    eng, fc, sent = _engine(tmp_path, lambda kw: "-" if "E07X" in kw["messages"][0]["content"] else "Alo?")
    asyncio.run(eng.handle([("sub", "Hello?")]))
    asyncio.run(eng.handle([("sub", "E07X")]))
    assert [m["type"] for m in sent] == ["sub", "clear"] and eng.last_sub is None


def test_oturum_bitince_bekleyen_ceviri_dusurulur_ve_baglam_sifirlanir(tmp_path):
    eng, fc, sent = _engine(tmp_path)

    async def senaryo():
        eng.loop = asyncio.get_running_loop()
        await eng.handle([("sub", "First line.")])
        assert eng.context and eng.last_sub
        gate = asyncio.Event()
        orig = fc.messages.create

        async def slow(**kw):
            await gate.wait()
            return await orig(**kw)
        fc.messages.create = slow
        task = asyncio.create_task(eng.handle([("sub", "Second line.")]))
        await asyncio.sleep(0.01)
        eng._end_session()  # stop/EOF
        gate.set()
        await task
        await asyncio.sleep(0.01)
    asyncio.run(senaryo())
    assert [m["type"] for m in sent] == ["sub", "clear"]
    assert eng.last_sub is None and not eng.context


def test_ps5_bekleme_stop_ile_kesilir(tmp_path, monkeypatch):
    fake = tmp_path / "ps5grab"
    fake.write_text('#!/bin/sh\ncase "$1" in\n discover) echo \'{"host":"h","name":"PS5","state":"ready"}\' ;;\n'
                    ' stream) sleep 60 ;;\nesac\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PS5GRAB", str(fake))
    (tmp_path / "regist.json").write_text("{}")
    eng = Engine(tmp_path, ocr=object())
    eng.start("ps5")
    time.sleep(1.5)  # codec bekleniyor (20 sn'lik bekleme)
    t0 = time.monotonic()
    assert eng.stop() is True
    assert time.monotonic() - t0 < 3 and eng.thread is None
    assert subprocess.run(["pgrep", "-f", f"{fake} stream"], capture_output=True).returncode != 0


def test_eski_isci_bitmeden_yenisi_baslamaz(tmp_path):
    eng = Engine(tmp_path, ocr=object())
    block = threading.Event()
    eng.thread = threading.Thread(target=block.wait, daemon=True)
    eng.thread.start()
    orig = threading.Thread.join
    try:
        threading.Thread.join = lambda self, timeout=None: orig(self, 0.1)
        with pytest.raises(RuntimeError):
            eng.start("klasor:/yok")
    finally:
        threading.Thread.join = orig
        block.set()
