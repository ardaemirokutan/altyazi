"""İzleme: /api/health, ntfy olayları, maliyet sayacı. Gerçek ağa/API'ye istek yok."""
import asyncio
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient

import cost
import notify
from conftest import FakeClient
from main import Engine, create_app
from translate import Translator


def usage(i, o):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_creation_input_tokens=0, cache_read_input_tokens=0)


class UsageClient(FakeClient):
    async def create(self, **kw):
        r = await super().create(**kw)
        r.usage = usage(1_000_000, 1_000_000)
        return r


def make_engine(tmp_path, client):
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Translator(s, c, l, client_factory=lambda k: client),
                 ocr=object())
    eng.settings.update({"anthropic_api_key": "sk-ant-test-0000000000", "notify": {"enabled": True}})
    sent = []
    eng.notifier._send = lambda *a: sent.append(a)
    return eng, sent


def test_maliyet_sayaci_state_ve_esik(tmp_path):
    eng, sent = make_engine(tmp_path, UsageClient())
    eng.settings.update({"notify": {"cost_limit_usd": 1.0}})
    tr, _ = asyncio.run(eng.translator.translate("Hello there", []))
    assert tr == "Çeviri"
    with TestClient(create_app(eng)) as c:
        st = c.get("/api/state").json()
    assert st["cost_today_usd"] == pytest.approx(0.60) and st["cost_month_usd"] == pytest.approx(0.60)
    assert [s[1] for s in sent] == []  # 0.60 < 1.0
    asyncio.run(eng.translator.translate("Second line", []))
    asyncio.run(eng.translator.translate("Third line", []))
    assert [s[1] for s in sent] == ["Altyazı: aylık maliyet eşiği"]  # ayda bir kez
    assert cost.Cost(tmp_path / "cost.json").month() == pytest.approx(1.80)  # kalıcı


def test_401_bildirimi(tmp_path):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    exc = anthropic.AuthenticationError("bad key", response=httpx.Response(401, request=req), body=None)
    eng, sent = make_engine(tmp_path, FakeClient(exc=exc))
    eng.local.available = False
    assert asyncio.run(eng.translator.translate("Hello", [])) == (None, "none")
    asyncio.run(eng.translator.translate("Hello again", []))
    assert [s[1] for s in sent] == ["Altyazı: Claude anahtarı reddedildi"]  # bekleme süresi tekrarı keser


def test_oturum_ve_uzun_hata_bildirimi_health(tmp_path):
    eng, sent = make_engine(tmp_path, FakeClient())
    eng.source = "ps5"
    n = eng.notifier
    eng.set_status("connecting", "PS5 bağlanıyor")
    eng.set_status("streaming", "PS5 1.2.3.4 (h264)")
    assert sent[-1][:2] == ("sunucu", "Altyazı başladı")
    eng.set_status("error", "already in use")
    eng.set_status("connecting", "")  # yeniden deneme sorunu bitirmez
    eng.set_status("error", "already in use")
    assert n.errors == 2
    n.tick()
    assert len(sent) == 1
    n.problem_since -= notify.LONG_ERROR_S
    with TestClient(create_app(eng)) as c:
        r = c.get("/api/health")
        assert r.status_code == 503 and r.json()["errors"] == 2 and r.json()["translator_ready"]
        n.tick()
        assert sent[-1][1:] == ("Altyazı: 5 dakikadır hata", "already in use")
        eng.set_status("idle", "Durduruldu")  # start() içindeki stop'un idle'ı ve yeni oturumun başı
        eng.set_status("streaming", "PS5")  # kalıcı hatayı sıfırlamaz (yalnız işlenen kare)
        assert c.get("/api/health").status_code == 503
        n.ok()  # _run: kare işlendi
        h = c.get("/api/health")
        assert h.status_code == 200 and h.json()["ok"] and h.json()["last_frame_age_s"] is None


def test_bildirim_kapali_ve_dogrulama(tmp_path):
    eng = Engine(tmp_path, ocr=object())
    sent = []
    eng.notifier._send = lambda *a: sent.append(a)
    eng.source = "ps5"
    eng.set_status("streaming", "x")
    assert sent == []  # varsayılan kapalı
    for bad in ({"topic": "a/b"}, {"enabled": "evet"}, {"cost_limit_usd": -1}):
        with pytest.raises(ValueError):
            eng.settings.update({"notify": bad})
    assert eng.settings["notify"]["topic"] == "sunucu"


def test_token_dosyasi_yoksa_sessiz(tmp_path, caplog):
    n = notify.Notifier({"notify": {"enabled": True, "topic": "t", "cost_limit_usd": 0}}, tmp_path / "yok")
    n._post("t", "baslik", "mesaj")  # ağa gitmeden çıkar
    assert "okunamadı" in caplog.text
