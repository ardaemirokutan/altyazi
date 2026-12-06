"""Otomatik isim rengi, geçmişten çeviri düzeltme, görülen isimler."""
import asyncio

from fastapi.testclient import TestClient

from conftest import FakeClient
from main import Engine, create_app
from settings import PALETTE, Settings
from translate import Cache, Translator

EVIL = {"Origin": "https://kotu.example"}


def test_otomatik_renk_ayrisir_ve_kalici(tmp_path):
    s = Settings(tmp_path)
    s.activate("GTA 6")
    assert s.auto_name_color("Lucia") is False  # zaten var
    assert s.auto_name_color("Brian") and s.auto_name_color("Dre")
    nc = s["style"]["name_colors"]
    assert nc["brian"] == PALETTE[0] and nc["dre"] == PALETTE[1]
    assert Settings(tmp_path)["style"]["name_colors"]["brian"] == PALETTE[0]  # kalıcı


def test_yeni_konusmaci_tv_stil_yayini(tmp_path):
    eng = Engine(tmp_path, ocr=object())
    sent = []

    async def bc(m):
        sent.append(m)
    eng.broadcast = bc
    asyncio.run(eng.handle([("sub", "Brian: Hello there.")]))
    st = [m for m in sent if m["type"] == "style"]
    assert st and st[0]["name_colors"]["brian"] == PALETTE[0]
    sent.clear()
    asyncio.run(eng.handle([("sub", "Brian: Hello again.")]))
    assert not [m for m in sent if m["type"] == "style"]  # ikinci kez yayın yok


def test_duzeltme_sozluk_degisince_de_kalir(tmp_path):
    cache = Cache(tmp_path / "c.db")
    fc = FakeClient("Makine")
    s = Settings(tmp_path)
    s.data["anthropic_api_key"] = "sk-test"
    tr = Translator(s, cache, type("L", (), {"available": False})(), lambda k: fc)
    assert asyncio.run(tr.translate("Hey,  Man", [])) == ("Makine", "claude")
    sid = cache.add_history(1.0, "Lucia", "Hey, man", "Makine", "claude")
    assert cache.correct(sid, "Ooo, dostum") and not cache.correct(999, "x")
    s.data["glossary"] = {"man": "kanka"}  # sistem talimatı değişti: normal önbellek anahtarı değişir
    n = len(fc.calls)
    assert asyncio.run(tr.translate("hey, MAN", [])) == ("Ooo, dostum", "cache")
    assert len(fc.calls) == n
    assert cache.history()[0]["tr"] == "Ooo, dostum"


def test_uclar(tmp_path):
    eng = Engine(tmp_path, ocr=object())
    sid = eng.cache.add_history(1.0, "Lucia", "Hi", "Selam", "claude")
    eng.cache.add_history(2.0, "Lucia", "Yo", "Yo", "claude")
    eng.cache.add_history(3.0, None, "Sign", "Tabela", "claude")
    with TestClient(create_app(eng)) as c:
        assert c.put(f"/api/history/{sid}", json={"tr": " Merhaba "}).status_code == 200
        assert [e for e in eng.cache.history() if e["id"] == sid][0]["tr"] == "Merhaba"
        assert c.put(f"/api/history/{sid}", json={"tr": ""}).status_code == 400
        assert c.put("/api/history/999", json={"tr": "x"}).status_code == 404
        assert c.put(f"/api/history/{sid}", json={"tr": "x"}, headers=EVIL).status_code == 403
        assert c.get("/api/history/speakers").json() == {"speakers": [{"name": "Lucia", "count": 2}]}
