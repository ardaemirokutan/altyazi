import asyncio

import anthropic
import httpx

from conftest import FakeClient
from settings import Settings
from translate import Cache, Translator, build_system


class FakeLocal:
    def __init__(self, available=True):
        self.available, self.calls = available, []

    def translate(self, text):
        self.calls.append(text)
        return "yerel çeviri"


def make(tmp_path, client, local=None, key="sk-ant-test-0000"):
    s = Settings(tmp_path)
    s.update({"anthropic_api_key": key, "glossary": {"Vice City": "Vice City", "cop": "aynasız"}})
    return Translator(s, Cache(tmp_path / "c.db"), local or FakeLocal(False), client_factory=lambda k: client), s


def run(c):
    return asyncio.run(c)


def test_claude_istek_sekli_ve_onbellek(tmp_path):
    fc = FakeClient("Ona güvenmek zorundayız.")
    t, s = make(tmp_path, fc)
    r = run(t.translate("We got to trust him.", ["Hello?"]))
    assert r == ("Ona güvenmek zorundayız.", "claude")
    kw = fc.calls[0]
    assert kw["model"] == "claude-haiku-5-5"
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "cop = aynasız" in kw["system"][0]["text"] and "Grand Theft Auto VI" in kw["system"][0]["text"]
    assert "Hello?" in kw["messages"][0]["content"] and "We got to trust him." in kw["messages"][0]["content"]
    # aynı metin (boşluk/büyük harf farkıyla) tekrar API'ye gitmez
    assert run(t.translate("we got to  trust him.", [])) == ("Ona güvenmek zorundayız.", "cache")
    assert len(fc.calls) == 1


def test_sistem_talimati_sabit(tmp_path):
    s = Settings(tmp_path)
    assert build_system(s) == build_system(s)  # prompt caching için bayt bayt aynı kalmalı


def test_gurultu_cevrilmez(tmp_path):
    t, _ = make(tmp_path, FakeClient("-"))
    assert run(t.translate("E07", [])) == (None, "noise")


def test_hata_olursa_yerel_yedek(tmp_path):
    err = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))
    loc = FakeLocal(True)
    t, _ = make(tmp_path, FakeClient(exc=err), loc)
    assert run(t.translate("Shut up.", [])) == ("yerel çeviri", "local")
    # yerel sonuç kalıcı önbelleğe yazılmaz (Claude dönünce iyileşsin)
    t.local.available = False
    assert run(t.translate("Shut up.", [])) == (None, "none")


def test_anahtar_yok_motor_yok_kaynak_gosterilmez(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    fc = FakeClient("x")
    t, _ = make(tmp_path, fc, key="")
    assert run(t.translate("Hello?", [])) == (None, "none")
    assert fc.calls == []


def test_yerel_motor_modeli_yoksa_yok(tmp_path):
    from translate import LocalEngine
    le = LocalEngine(tmp_path / "yok")
    assert le.available is False and le.reason


class SlowClient(FakeClient):
    """Her istek 50 ms sürer; aynı anda kaç istek açık olduğunu izler."""

    def __init__(self):
        super().__init__(lambda kw: kw["messages"][0]["content"].rsplit("\n", 1)[1].upper())
        self.open = self.max_open = 0

    async def create(self, **kw):
        self.open += 1
        self.max_open = max(self.max_open, self.open)
        await asyncio.sleep(0.05)
        self.open -= 1
        return await super().create(**kw)


def test_spekulatif_ceviri_tek_istek_ve_sira(tmp_path):
    from translate import CLAUDE_PARALLEL
    assert CLAUDE_PARALLEL == 2
    fc = SlowClient()
    t, _ = make(tmp_path, fc)

    async def senaryo():
        t.prefetch("Hello there.", [])  # erken başlar
        t.prefetch("Hello there.", [])  # aynı metin ikinci kez başlamaz
        await asyncio.sleep(0)
        t.prefetch("Other line.", [])  # bir yer boş: o da başlar
        await asyncio.sleep(0)
        t.prefetch("Third.", [])  # iki yer dolu: spekülatif sıraya girmez
        a = await t.translate("Hello there.", [])  # süren isteğe katılır
        b, c, d = await asyncio.gather(t.translate("One.", []), t.translate("Two.", []), t.translate("Three.", []))
        return a, b, c, d

    a, b, c, d = run(senaryo())
    assert a == ("HELLO THERE.", "claude") and (b, c, d) == (("ONE.", "claude"), ("TWO.", "claude"), ("THREE.", "claude"))
    assert [kw["messages"][0]["content"] for kw in fc.calls] == [
        "Translate:\nHello there.", "Translate:\nOther line.", "Translate:\nOne.", "Translate:\nTwo.",
        "Translate:\nThree."]
    assert fc.max_open == 2  # aynı anda en çok iki istek
    assert run(t.translate("hello  there.", [])) == ("HELLO THERE.", "cache")


def test_isitma_cikti_istemez(tmp_path):
    fc = FakeClient("x")
    t, _ = make(tmp_path, fc)
    run(t.warm())
    assert fc.calls[0]["max_tokens"] == 0 and fc.calls[0]["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_bayat_istek_apiye_gitmez(tmp_path):
    fc = SlowClient()
    t, _ = make(tmp_path, fc)
    seq = [0]

    async def satir(src):
        seq[0] += 1
        mine = seq[0]
        return await t.translate(src, [], lambda: mine == seq[0])

    async def senaryo():
        t.prefetch("Spec.", [])  # iki yer dolu: spekülatif + One.
        a = asyncio.ensure_future(satir("One."))
        await asyncio.sleep(0.01)  # Two. sırada beklerken yerini Three.'e bırakır
        b = asyncio.ensure_future(satir("Two."))
        await asyncio.sleep(0)
        c = asyncio.ensure_future(satir("Three."))
        return await asyncio.gather(a, b, c)

    a, b, c = run(senaryo())
    assert b == (None, "stale") and c == ("THREE.", "claude")
    assert [kw["messages"][0]["content"] for kw in fc.calls] == ["Translate:\nSpec.", "Translate:\nOne.",
                                                                  "Translate:\nThree."]


def test_ret_ayri_sonuc(tmp_path):
    fc = FakeClient("x")

    async def ret(**kw):
        return type("R", (), {"stop_reason": "refusal", "content": []})()
    fc.messages.create = ret
    t, _ = make(tmp_path, fc)
    assert run(t.translate("Kill him.", [])) == (None, "refused")


def test_claude_hatasindan_sonra_30_sn_yerel_once(tmp_path):
    err = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))
    fc = FakeClient(exc=err)
    t, _ = make(tmp_path, fc, FakeLocal(True))
    assert run(t.translate("One.", [])) == ("yerel çeviri", "local")
    assert run(t.translate("Two.", [])) == ("yerel çeviri", "local")
    assert len(fc.calls) == 1  # kesintide her satır 8 sn zaman aşımını beklemez


def test_akil_yurutme_sizintisi_ekrana_cikmaz(tmp_path):
    # gerçek Haiku çıktısı ('cean each'): açıklama + boş satır + çeviri
    leak = 'cean each" is likely "Clean each" -> short UI order.\n\nHer birini temizle'
    t, _ = make(tmp_path, FakeClient(leak))
    assert run(t.translate("cean each", [])) == ("Her birini temizle", "claude")
    two = "Lori! Geliyoruz!\nKingfisher'ları oyala"
    t, _ = make(tmp_path / "2", FakeClient(two))
    assert run(t.translate("Lori! We're coming!\nHold off the Kingfishers", []))[0] == two


def test_elle_yazilan_tire_gurultu_sayilmaz(tmp_path):
    t, _ = make(tmp_path, FakeClient("-"))
    sid = t.cache.add_history(0, None, "Hello there", "Merhaba", "claude")
    assert t.cache.correct(sid, "-")
    assert run(t.translate("Hello there", [])) == ("-", "cache")


def test_yeniden_cevir_onbellegi_atlar_gecmisi_gunceller_duzeltmeye_dokunmaz(tmp_path):
    from fastapi.testclient import TestClient
    from main import Engine, create_app
    fc = FakeClient("Yeni çeviri")
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Translator(s, c, FakeLocal(False), client_factory=lambda k: fc))
    eng.settings.update({"anthropic_api_key": "sk-ant-test-0000"})
    t, cache = eng.translator, eng.cache
    cache.put(Cache.key(build_system(t.s), t.s["claude_model"], "Hello there"), "Eski")
    a = cache.add_history(0, None, "Hello there", "Eski", "claude")
    b = cache.add_history(1, None, "Other line", "Düzeltilmiş", "claude")
    cache.correct(b, "Düzeltilmiş")
    with TestClient(create_app(eng)) as c:
        o = {"Origin": "http://testserver"}
        assert c.post(f"/api/history/{a}/retranslate", headers=o).json() == {"tr": "Yeni çeviri"}
        assert len(fc.calls) == 1 and run(t.translate("Hello there", [])) == ("Yeni çeviri", "cache")
        assert [e["tr"] for e in c.get("/api/history").json()["entries"] if e["id"] == a] == ["Yeni çeviri"]
        assert c.post(f"/api/history/{b}/retranslate", headers=o).status_code == 409 and len(fc.calls) == 1
        assert c.post("/api/history/99/retranslate", headers=o).status_code == 404


def test_gecmis_yeniden_cevirirken_kaydedilen_duzeltme_ezilmez(tmp_path):
    cache = Cache(tmp_path / "c.db")
    a = cache.add_history(0, None, "Hello there", "Eski", "claude")
    assert cache.set_history_tr(a, "Yeni") is True
    cache.correct(a, "Elle")  # Claude beklenirken kaydedildi
    assert cache.set_history_tr(a, "Model") is False
    assert cache.history()[0]["tr"] == "Elle"


def test_yeniden_cevir_yerel_motor_secilince_yereli_kullanir(tmp_path):
    fc = FakeClient("Claude")
    t, s = make(tmp_path, fc, local=FakeLocal(True))
    s.update({"engine": "local"})
    assert run(t.retranslate("Hello there")) == "yerel çeviri" and fc.calls == []
    t2, _ = make(tmp_path / "b", fc, local=FakeLocal(True), key="")
    assert run(t2.retranslate("Hello there")) == "yerel çeviri"
