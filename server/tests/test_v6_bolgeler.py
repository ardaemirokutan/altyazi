"""Sözleşme v6: ek bölgeler (bildirim/kutu). Geri uyum, telefonla ayrışma, kısa bildirim. Ağa/API'ye istek yok."""
import asyncio
import json

import numpy as np
import pytest

from main import Engine
from settings import Settings
from test_inceleme3 import Ceviri, Ocr
from test_v5_telefon import kutu

BOLGE = {"top": .05, "bottom": .2, "left": .02, "right": .35}
TEL = {"top": .1, "bottom": .6, "left": .6, "right": .95}


class SabitOcr(Ocr):
    """Her okumada verilen satırlar (kırpma koordinatı); okunma sayısını tutar."""

    def __init__(self, rows=()):
        super().__init__()
        self.sabit = list(rows)

    def read(self, img):
        self.n += 1
        self.rows = list(self.sabit)
        return []


def satir(text, y=20):
    return (y + 10, 20, text, 1.0, (10, y, 200, y + 20))


def motor(tmp_path, gecikme=0.0, ceviri=None):
    c = ceviri or Ceviri(gecikme=lambda src: gecikme)
    eng = Engine(tmp_path, translator_factory=lambda s, ca, l: c, ocr=Ocr())
    sent = []

    async def bc(m):
        sent.append(m)
    eng.broadcast = bc
    return eng, sent


def alanlar(*kinds, every_n=1):
    return [{"name": f"b{i}", "kind": k, "every_n": every_n, "region": BOLGE} for i, k in enumerate(kinds)]


def test_ayar_dogrulama_ve_eski_profil_gocu(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"profiles": {"Eski": {
        "game_name": "X", "region": BOLGE, "phone_region": None, "glossary": {}, "instruction": "",
        "name_colors": {}, "default_name_color": "#F5B83D"}}, "active_profile": "Eski"}), "utf-8")
    s = Settings(tmp_path)
    assert s["areas"] == []
    s.put_profile("Eski", {"areas": [{"name": " Bildirim ", "kind": "bildirim", "region": BOLGE}]})
    assert s["areas"] == [{"name": "Bildirim", "kind": "bildirim", "every_n": 3, "region": BOLGE}]
    for kotu in (alanlar("bildirim") * 2, alanlar(*["kutu"] * 5), [{**alanlar("x")[0]}],
                 [{**alanlar("kutu")[0], "every_n": 0}], [{**alanlar("kutu")[0], "region": {**BOLGE, "top": .5, "bottom": .4}}]):
        with pytest.raises(ValueError):
            s.put_profile("Eski", {"areas": kotu})
    s.update({"areas": alanlar("kutu")})  # eski istemci yolu: üst düzey alan etkin profile yazılır
    assert s.profiles()["profiles"]["Eski"]["areas"][0]["kind"] == "kutu"


def test_ek_bolge_mesaji_zone_alanli_ve_key_sayaci_ortak(tmp_path):
    eng, _ = motor(tmp_path)
    eng.settings.update({"phone_region": TEL, "areas": alanlar("bildirim")})
    eng._phone_ocr = SabitOcr([satir("Meet me at the docks.")])
    zo = SabitOcr([satir("New message from Lucia.")])
    eng._zone_ocr = lambda: zo
    eng.zones = eng._zones()
    frame = np.full((720, 1280, 3), 60, np.uint8)
    ev = eng.process_frame(frame, 0)
    tel = [(k, g["key"], g.get("zone"), g.get("kind")) for k, _, area, g in ev if area == "phone"]
    assert tel == [("cover", 1, None, None), ("cover", 2, "b0", "bildirim")]
    asyncio.run(eng.handle(ev))
    # eski TV bunu telefon balonu gibi çizer: area phone + key; yeni alanlar zone ve kind
    assert eng._phone_cover[2]["area"] == "phone" and eng._phone_cover[2]["zone"] == "b0"
    assert "zone" not in eng._phone_cover[1]


def test_karede_en_cok_bir_ek_bolge_every_n(tmp_path):
    eng, _ = motor(tmp_path)
    eng.settings.update({"areas": alanlar("bildirim", "kutu", every_n=2)})
    ocrs = []

    def yeni():
        ocrs.append(SabitOcr())
        return ocrs[-1]
    eng._zone_ocr = yeni
    eng.zones = eng._zones()
    frame = np.full((720, 1280, 3), 60, np.uint8)
    okunan = []
    for i in range(6):
        once = [o.n for o in ocrs]
        eng.process_frame(frame, i * 0.17)
        okunan.append(sum(o.n for o in ocrs) - sum(once))
    assert okunan == [1, 1, 1, 1, 1, 1] and [o.n for o in ocrs] == [3, 3]


def test_telefon_clear_ek_bolgeyi_silmez_ve_tersi(tmp_path):
    eng, sent = motor(tmp_path, gecikme=0.05)

    async def senaryo():
        await eng.handle([("cover", "Hi.", "phone", {**kutu(.5), "key": 1}),
                          ("cover", "Mission passed.", "phone", {**kutu(.1), "key": 2, "zone": "b0", "kind": "kutu"})])
        s = asyncio.ensure_future(eng.handle([("sub", "Mission passed.", "phone",
                                               {**kutu(.1), "key": 2, "zone": "b0", "kind": "kutu"})]))
        await asyncio.sleep(0.01)
        await eng.handle([("clear", None, "phone", {"key": None})])  # telefon kapandı
        await s
        assert set(eng._phone_cover) == {2}
        # ek bölge sıfırlanınca telefon balonu kalır, ek bölgeninki key'le silinir
        await eng.handle([("cover", "Hi.", "phone", {**kutu(.5), "key": 3})])
        await eng.reset_zones()
    asyncio.run(senaryo())
    subs = [m for m in sent if m["type"] == "sub"]
    assert len(subs) == 1 and subs[0]["key"] == 2 and subs[0]["zone"] == "b0" and subs[0]["tr"] == "MISSION PASSED."
    assert set(eng._phone_cover) == {3}
    assert {"type": "clear", "area": "phone", "key": 2} in sent
    assert [m for m in sent if m["type"] == "clear" and m.get("key") is None] == [{"type": "clear", "area": "phone"}]


def test_ek_bolge_bosalinca_keysiz_clear_gitmez(tmp_path):
    eng, _ = motor(tmp_path)
    eng.settings.update({"areas": alanlar("bildirim")})
    zo = SabitOcr([satir("Objective updated.")])
    eng._zone_ocr = lambda: zo
    eng.zones = eng._zones()
    frame = np.full((720, 1280, 3), 60, np.uint8)
    eng.process_frame(frame, 0)
    zo.sabit = []
    ev = eng.process_frame(frame, 1.0)
    assert [(k, g["key"]) for k, _, _, g in ev] == [("clear", 1)]


def test_kisa_bildirim_cevirisi_kutu_kaybolsa_da_yayinlanir_baglamsiz(tmp_path):
    baglam = []

    class Kayit(Ceviri):
        async def translate(self, src, context, wanted=None):
            baglam.append((src, list(context)))
            return await super().translate(src, context, wanted)
    eng, sent = motor(tmp_path, ceviri=Kayit(gecikme=lambda src: 0.05))
    eng.context.extend(["Önceki diyalog."])

    async def senaryo():
        for key, kind in ((1, "bildirim"), (2, "kutu")):
            g = {**kutu(.1), "key": key, "zone": "b0", "kind": kind}
            await eng.handle([("cover", f"Text {key}.", "phone", g)])
            s = asyncio.ensure_future(eng.handle([("sub", f"Text {key}.", "phone", g)]))
            await asyncio.sleep(0.01)
            await eng.handle([("clear", None, "phone", {"key": key})])  # kutu çeviri gelmeden kayboldu
            await s
    asyncio.run(senaryo())
    subs = [m for m in sent if m["type"] == "sub"]
    assert [(m["key"], m["kind"]) for m in subs] == [(1, "bildirim")] and subs[0]["box"]["top"] == .1
    assert baglam == [("Text 1.", []), ("Text 2.", ["Önceki diyalog."])]


def test_bolge_degisince_reset_ve_yoldaki_eski_key_cizilmez(tmp_path):
    from fastapi.testclient import TestClient
    from main import create_app
    eng, sent = motor(tmp_path)
    eng.key_n = 4
    with TestClient(create_app(eng)) as c:
        c.portal.call(eng.handle, [("cover", "X.", "phone", {**kutu(.1), "key": 4, "zone": "b0", "kind": "kutu"})])
        seq = eng.zone_seq
        assert c.put("/api/settings", json={"areas": alanlar("kutu")}).status_code == 200
        assert eng.zone_seq == seq + 1 and len(eng.zones) == 1 and not eng._phone_cover
        assert {"type": "clear", "area": "phone", "key": 4} in sent
        n = len(sent)
        c.portal.call(eng.handle, [("cover", "X.", "phone", {**kutu(.1), "key": 4, "zone": "b0", "kind": "kutu"})])
        assert len(sent) == n
        assert c.put("/api/settings", json={"areas": alanlar(*["kutu"] * 5)}).status_code == 400


def test_kilit_bekleyen_eski_bolge_bildirimi_reset_sonrasi_yayinlanmaz(tmp_path):
    eng, sent = motor(tmp_path, gecikme=0.05)

    async def senaryo():
        g = lambda k: {**kutu(.1), "key": k, "zone": "b0", "kind": "bildirim"}
        a = asyncio.ensure_future(eng.handle([("sub", "Text 1.", "phone", g(1))]))
        await asyncio.sleep(0.01)  # 1 kilidi tutuyor
        b = asyncio.ensure_future(eng.handle([("sub", "Text 2.", "phone", g(2))]))  # kilitte bekliyor
        await asyncio.sleep(0.01)
        eng.key_n = 2
        await eng.reset_zones()
        await asyncio.gather(a, b)
    asyncio.run(senaryo())
    assert [m["key"] for m in sent if m["type"] == "sub"] == []


def test_eski_fixture_zone_regions_yoksa_bolge_adlari_bos():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "olcum"))
    from olc import bolge_adlari
    assert bolge_adlari({"zone": [{"zone": "x"}]}, 1) == []
    assert bolge_adlari({"zone_regions": {"a": {}, "b": {}}}, 1) == ["a"]
