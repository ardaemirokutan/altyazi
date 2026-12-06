"""Sözleşme v11: hibrit çeviri (yerel önce, Claude aynı id/key ile yerinde)."""
import asyncio
import json

import pytest

from conftest import FakeClient
from main import Engine
from settings import Settings
from translate import Cache, Translator, build_system


class FakeLocal:
    def __init__(self, available=True):
        self.available, self.calls = available, []

    def translate(self, text):
        self.calls.append(text)
        return "yerel çeviri"


class Yavas(FakeClient):
    async def create(self, **kw):
        await asyncio.sleep(0.05)  # Claude yerelden geç döner
        return await super().create(**kw)


def motor(tmp_path, reply="Claude çevirisi", local=True):
    fc, loc = Yavas(reply), FakeLocal(local)
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Translator(s, c, loc, client_factory=lambda k: fc))
    eng.settings.update({"anthropic_api_key": "sk-ant-test-0000"})
    sent = []

    async def bc(m):
        sent.append(m)
    eng.broadcast = bc
    return eng, sent, loc


def subs(sent):
    return [m for m in sent if m["type"] == "sub"]


def test_yerel_once_claude_ayni_id_ile_ikinci_sub_gecmis_guncellenir(tmp_path):
    eng, sent, _ = motor(tmp_path)
    asyncio.run(eng.handle([("sub", "Grab the bag.", "main", {}, (0.0, 0.1))]))
    a, b = subs(sent)
    assert (a["tr"], a["engine"], b["tr"], b["engine"]) == ("yerel çeviri", "local", "Claude çevirisi", "claude")
    assert a["id"] == b["id"] and a["ts"] == b["ts"]
    assert eng.cache.history()[0]["tr"] == "Claude çevirisi" and len(eng.cache.history()) == 1
    assert eng.last_sub["tr"] == "Claude çevirisi" and list(eng.context) == ["Grab the bag."]
    assert len(eng.lats) == 1 and "lat" in a and "lat" in b  # ortanca ilk görünen sub'dan


def test_kapak_key_ikinci_subda_ayni(tmp_path):
    eng, sent, _ = motor(tmp_path)
    eng.cover_key = 3
    asyncio.run(eng.handle([("sub", "Grab the bag.", "main", {"key": 3, "box": {"top": .8}})]))
    assert [(m["key"], m["engine"]) for m in subs(sent)] == [(3, "local"), (3, "claude")]


def test_claude_yerelle_ayniysa_ikinci_sub_yok(tmp_path):
    eng, sent, _ = motor(tmp_path, reply="yerel çeviri")
    asyncio.run(eng.handle([("sub", "Grab the bag.", "main", {})]))
    assert [m["engine"] for m in subs(sent)] == ["local"]


def test_bayatsa_claude_yayinlanmaz_ama_onbellege_ve_gecmise_girer(tmp_path):
    eng, sent, _ = motor(tmp_path)

    async def senaryo():
        t = asyncio.ensure_future(eng.handle([("sub", "Grab the bag.", "main", {})]))
        await asyncio.sleep(0.02)  # yerel yayınlandı, Claude yolda
        eng.seq += 1  # yeni satır geldi
        await t
    asyncio.run(senaryo())
    assert [m["engine"] for m in subs(sent)] == ["local"]
    t = eng.translator
    assert eng.cache.get(Cache.key(build_system(t.s), t.s["claude_model"], "Grab the bag.")) == "Claude çevirisi"
    assert eng.cache.history()[0]["tr"] == "Claude çevirisi"


@pytest.mark.parametrize("reply", ["-", "The input is an OCR fragment, not a sentence."])
def test_noise_ya_da_supheli_yerel_metni_temizler(tmp_path, reply):
    eng, sent, _ = motor(tmp_path, reply=reply)
    asyncio.run(eng.handle([("sub", "Grab the bag.", "main", {})]))
    assert [(m["type"], m.get("engine")) for m in sent] == [("sub", "local"), ("clear", None)]
    assert eng.last_sub is None


def test_onbellekte_varsa_yerel_calismaz(tmp_path):
    eng, sent, loc = motor(tmp_path)
    asyncio.run(eng.handle([("sub", "Grab the bag.", "main", {})]))
    sent.clear()
    asyncio.run(eng.handle([("sub", "Grab the bag.", "main", {})]))
    assert [(m["tr"], m["engine"]) for m in subs(sent)] == [("Claude çevirisi", "cache")] and len(loc.calls) == 1


def test_hibrit_kapali_ya_da_yerel_model_yoksa_bugunku_gibi(tmp_path):
    eng, sent, loc = motor(tmp_path / "a")
    eng.settings.update({"hybrid": False})
    asyncio.run(eng.handle([("sub", "Grab the bag.", "main", {})]))
    assert [m["engine"] for m in subs(sent)] == ["claude"] and loc.calls == []
    eng, sent, loc = motor(tmp_path / "b", local=False)
    asyncio.run(eng.handle([("sub", "Grab the bag.", "main", {})]))
    assert [m["engine"] for m in subs(sent)] == ["claude"] and loc.calls == []


def _telefon(eng, g, text="Hey, you up?"):
    async def senaryo():
        await eng.handle([("cover", text, "phone", g)])
        await eng.handle([("sub", text, "phone", g)])
    asyncio.run(senaryo())


def test_telefon_ve_ek_bolge_yerel_once_claude_ayni_key(tmp_path):
    eng, sent, _ = motor(tmp_path)
    g = {"key": 1, "box": {"top": .1, "bottom": .2, "left": .6, "right": .9}, "line_h": .03, "lines": 1}
    _telefon(eng, g)
    _telefon(eng, {**g, "key": 2, "zone": "b0", "kind": "kutu"}, "New objective")
    s = subs(sent)
    assert [(m["key"], m["engine"]) for m in s] == [(1, "local"), (1, "claude"), (2, "local"), (2, "claude")]
    assert s[0]["id"] == s[1]["id"] and s[2]["id"] == s[3]["id"]
    assert {e["tr"] for e in eng.cache.history()} == {"Claude çevirisi"}


def test_telefon_noise_yerel_balonu_temizler(tmp_path):
    eng, sent, _ = motor(tmp_path, reply="-")
    _telefon(eng, {"key": 1, "box": {"top": .1, "bottom": .2, "left": .6, "right": .9}, "line_h": .03, "lines": 1})
    assert [(m["type"], m.get("engine")) for m in sent if m["type"] != "cover"] == [("sub", "local"), ("clear", None)]
    assert sent[-1] == {"type": "clear", "area": "phone", "key": 1}


def test_ayar_hybrid_varsayilan_acik_dogrulanir(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"engine": "claude"}), "utf-8")  # v11 öncesi dosya
    s = Settings(tmp_path)
    assert s["hybrid"] is True
    with pytest.raises(ValueError):
        s.update({"hybrid": 1.5})
    s.update({"hybrid": False})
    assert Settings(tmp_path)["hybrid"] is False
