"""Sözleşme v4: erken yama (cover), geç çeviri, cover clear gecikmesi, satır öbekleri (rows)."""
import asyncio

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from conftest import FakeClient
from main import Engine
from test_e2e import ocr
from textproc import Stabilizer, subtitle_rows
from translate import Translator


def cover_stab():
    s = Stabilizer(800)
    s.cover = True
    return s


def feed(stab, seq, dt=1 / 6):
    out = []
    for i, text in enumerate(seq):
        out += [(round(i * dt, 2), *e) for e in stab.feed(text, i * dt)]
    return out


def test_yeni_metin_ilk_karede_cover_titreme_yeni_cover_uretmez():
    a = "Remind me who set us up with Moses again?"
    ev = feed(cover_stab(), [a, a.replace("Moses", "Mbses"), a, a, a, a, a])
    assert ev[0] == (0.0, "cover", a)  # ilk karede, kararlılık beklenmeden
    assert [e[1] for e in ev] == ["cover", "sub"]


def test_metin_degisince_ve_daktiloda_yeni_cover():
    a, b = "We drive to the docks.", "Nobody talks to the cops."
    ev = feed(cover_stab(), [a] * 4 + [b] * 4)
    assert [(e[1], e[2]) for e in ev] == [("cover", a), ("sub", a), ("cover", b), ("sub", b)]
    # daktilo: uzayan metin yeni key almaz (cover fırtınası); kutuyu main aynı key'le tazeler
    full = "We got to trust him. I mean, he swapped the plates."
    ev = feed(cover_stab(), [full[:20], full[:23], full[:35], full] + [full] * 6)
    assert [e[2] for e in ev if e[1] == "cover"] == [full[:20]]
    assert [e[2] for e in ev if e[1] == "sub"] == [full]


def test_kararsiz_metnin_yamasi_da_temizlenir_cover_gecikmesi_800ms():
    a = "Go!"
    st = cover_stab()
    assert st.feed(a, 0.0) == [("cover", a)]
    assert st.feed("", 0.1) == []
    assert st.feed("", 0.8) == []  # 700 ms: eski 500 ms kuralında silinirdi
    assert st.feed("", 0.95) == [("clear", None)]
    # cover modu kapalıyken eski davranış: cover yok, 500 ms
    plain = Stabilizer(800)
    assert feed(plain, ["Hey.", "Hey.", "Hey.", "", "", "", ""], dt=0.25) == [(0.5, "sub", "Hey."), (1.25, "clear", None)]


def _row(y0, y1, txt, x0=100, x1=500):
    return ((y0 + y1) / 2, y1 - y0, txt, 0.95, (x0, y0, x1, y1))


def test_uzak_obek_elenir_bitisik_satirlar_kalir():
    gorev = _row(0, 30, "Go to the docks.", 200, 400)
    s1, s2 = _row(90, 132, "We drive to the docks, grab the bag,"), _row(124, 166, "and nobody talks to the cops.")
    assert subtitle_rows([gorev, s1, s2]) == [s1, s2]
    assert subtitle_rows([s1, s2]) == [s1, s2]
    assert subtitle_rows([s1, _row(140, 170, "E07")]) == [s1]  # çöp satır öbeğe girmez


def test_gorev_yazisi_altyazi_ve_kutuya_girmez(tmp_path):
    img = Image.new("RGB", (1280, 720), (52, 78, 41))
    d = ImageDraw.Draw(img)
    d.text((300, 522), "Go to the Vice City docks.", font=ImageFont.load_default(size=22), fill=(255, 220, 80))
    f = ImageFont.load_default(size=30)
    d.text((420, 630), "LUCIA: Hey, babe, what you doing?", font=f, fill=(255, 255, 255),
           stroke_width=2, stroke_fill=(0, 0, 0))
    frame = np.array(img)[:, :, ::-1].copy()
    eng = Engine(tmp_path, ocr=ocr())
    ev = [e for i in range(6) for e in eng.process_frame(frame, i / 6)]
    cov = [e for e in ev if e[0] == "cover"]
    sub = [e for e in ev if e[0] == "sub"]
    assert len(cov) == 1 and len(sub) == 1 and "docks" not in sub[0][1]
    geo = cov[0][3]
    assert geo["box"]["top"] > 600 / 720 and len(geo["rows"]) == 1 and geo["key"] == sub[0][3]["key"]


def _engine(tmp_path):
    fc = FakeClient("Çeviri")
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Translator(s, c, l, client_factory=lambda k: fc),
                 ocr=object())
    eng.settings.update({"anthropic_api_key": "sk-ant-test-1234"})
    sent = []

    async def bc(msg):
        sent.append(msg)
    eng.broadcast = bc
    return eng, fc, sent


def _gecikmeli(fc):
    gate = asyncio.Event()
    orig = fc.messages.create

    async def slow(**kw):
        await gate.wait()
        return await orig(**kw)
    fc.messages.create = slow
    return gate


def test_clear_sonrasi_gelen_ceviri_yayinlanir_ama_last_sub_olmaz(tmp_path):
    eng, fc, sent = _engine(tmp_path)
    geo = {"key": 3, "box": {"left": .4, "top": .8, "right": .6, "bottom": .85}}
    eng.cover_key = 3  # process_frame'in son cover'a verdiği key

    async def senaryo():
        eng.loop = asyncio.get_running_loop()
        gate = _gecikmeli(fc)
        await eng.handle([("cover", "Go!", "main", geo)])
        task = asyncio.create_task(eng.handle([("sub", "Go!", "main", geo)]))
        await asyncio.sleep(0.01)
        await eng.handle([("clear", None)])
        gate.set()
        await task
    asyncio.run(senaryo())
    assert [m["type"] for m in sent] == ["cover", "clear", "sub"]
    assert sent[0]["key"] == sent[2]["key"] == 3 and sent[2]["tr"] == "Çeviri"
    assert eng.last_sub is None


def test_clear_sonrasi_ceviri_durdurulunca_atilir(tmp_path):
    import threading
    eng, fc, sent = _engine(tmp_path)
    stop = threading.Event()

    async def senaryo():
        eng.loop = asyncio.get_running_loop()
        gate = _gecikmeli(fc)
        task = asyncio.create_task(eng.handle([("sub", "Go!")], stop))
        await asyncio.sleep(0.01)
        await eng.handle([("clear", None)], stop)
        stop.set()
        gate.set()
        await task
    asyncio.run(senaryo())
    assert [m["type"] for m in sent] == []


# --- e2e/denetim düzeltmeleri (2026-12-05) ---
def test_kisa_altyazi_uzun_tabeladan_kucukse_de_secilir():
    tabela = _row(0, 24, "Lose the cops.", 300, 560)
    no = _row(120, 150, "No.", 600, 650)
    assert subtitle_rows([tabela, no]) == [no]


def test_gosterilenin_uzun_varyanti_yeni_cover_uretmez():
    a = "Keep down. Stay close to 'em."
    st = cover_stab()
    ev = feed(st, [a] * 4 + [a + " x"] * 3)
    assert [e[1] for e in ev] == ["cover", "sub"]


def test_konusmaci_ayni_bicimli_kucuk_harfler():
    from textproc import split_speaker
    assert split_speaker("JAsoN: You got the sticks?") == ("Jason", "You got the sticks?")
    assert split_speaker("Note: this") == (None, "Note: this")
    assert split_speaker("JAbeN: x") == (None, "JAbeN: x")  # iki ayrı biçimli küçük harf: ad değil


def test_acik_zeminde_yazi_rengi_kontur_olmaz():
    from ocr import geometry
    img = Image.new("RGB", (1280, 720), (235, 230, 220))
    d = ImageDraw.Draw(img)
    f = ImageFont.load_default(size=30)
    d.text((420, 600), "Hey, babe, what you doing?", font=f, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    l, t, r, b = d.textbbox((420, 600), "Hey, babe, what you doing?", font=f)
    rows = [((t + b) / 2, b - t, "Hey, babe, what you doing?", .95, (l - 4, t - 6, r + 4, b + 6))]
    geo = geometry(np.array(img)[:, :, ::-1].copy(), {"top": 0, "bottom": 1, "left": 0, "right": 1}, rows)
    assert sum(int(geo["text_color"][i:i + 2], 16) for i in (1, 3, 5)) > 600, geo["text_color"]


def _bekleyen_ceviri(tmp_path, before, after, text="Go!", placement="cover"):
    """sub çevirisi beklerken after olayları işlenir; yayınlanan mesajlar döner."""
    eng, fc, sent = _engine(tmp_path)
    eng.settings.update({"style": {"placement": placement}})
    geo = {"key": 1, "box": {"left": .4, "top": .8, "right": .6, "bottom": .85}}

    async def senaryo():
        eng.loop = asyncio.get_running_loop()
        gate = _gecikmeli(fc)
        eng.cover_key = 1
        await eng.handle(before(geo))
        task = asyncio.create_task(eng.handle([("sub", text, "main", geo)]))
        await asyncio.sleep(0.01)
        for e in after:
            if e[0] == "cover":
                eng.cover_key = e[3]["key"]
        await eng.handle(after)
        gate.set()
        await task
    asyncio.run(senaryo())
    return eng, sent


def test_bekleyen_ceviri_yeni_metnin_yamasi_gelince_atilir(tmp_path):
    g2 = {"key": 2, "box": {"left": .3, "top": .8, "right": .7, "bottom": .85}}
    eng, sent = _bekleyen_ceviri(tmp_path, lambda g: [("cover", "Go!", "main", g)], [("cover", "Run, now.", "main", g2)])
    assert [m["type"] for m in sent] == ["cover", "cover"] and eng.last_sub is None


def test_bekleyen_ceviri_ayni_metnin_yeni_yamasina_baglanir(tmp_path):
    g2 = {"key": 2, "box": {"left": .3, "top": .8, "right": .7, "bottom": .85}}
    eng, sent = _bekleyen_ceviri(tmp_path, lambda g: [("cover", "Go!", "main", g)], [("cover", "Go!", "main", g2)])
    assert [m["type"] for m in sent] == ["cover", "cover", "sub"]
    assert sent[2]["key"] == 2 and sent[2]["box"] == g2["box"]


def test_fixed_yerlesimde_clear_sonrasi_ceviri_atilir(tmp_path):
    eng, sent = _bekleyen_ceviri(tmp_path, lambda g: [], [("clear", None)], placement="fixed")
    assert [m["type"] for m in sent] == []


def test_yeni_istemciye_yama_ve_ayni_keyli_altyazi(tmp_path):
    from fastapi.testclient import TestClient
    from main import create_app
    eng = Engine(tmp_path, ocr=object())
    eng.last_cover = ("B", {"type": "cover", "area": "main", "key": 5, "box": {}})
    eng.last_sub = {"type": "sub", "key": 4, "tr": "eski"}
    with TestClient(create_app(eng)) as c:
        with c.websocket_connect("/ws") as ws:
            types = [ws.receive_json()["type"] for _ in range(3)]
            assert types == ["style", "status", "cover"]
    eng.last_sub["key"] = 5
    with TestClient(create_app(eng)) as c:
        with c.websocket_connect("/ws") as ws:
            assert [ws.receive_json()["type"] for _ in range(4)] == ["style", "status", "cover", "sub"]


def test_zemin_degisince_ayni_keyle_yama_tazelenir(tmp_path):
    def kare(bg):
        img = Image.new("RGB", (1280, 720), bg)
        ImageDraw.Draw(img).text((420, 630), "Hey, babe, what you doing?", font=ImageFont.load_default(size=30),
                                 fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
        return np.array(img)[:, :, ::-1].copy()
    eng = Engine(tmp_path, ocr=ocr())
    eng.settings["style"]["patch"] = "oyun"  # v9: renk tazeleme yalnız oyun-rengi yamasında; kutuda yok (test_v9)
    ev = [e for i in range(3) for e in eng.process_frame(kare((40, 60, 40)), i / 6)]
    ev += [e for i in range(3, 5) for e in eng.process_frame(kare((200, 120, 60)), i / 6)]
    cov = [e for e in ev if e[0] == "cover"]
    assert len(cov) == 2 and cov[0][3]["key"] == cov[1][3]["key"] == 1 and cov[0][3]["cover"] != cov[1][3]["cover"]


def test_fixed_yeni_satir_gorulunce_eski_ceviri_kalkar_ve_gecikme_olculur(tmp_path):
    """fixed: yeni metnin spekülatif olayı ekrandaki eski Türkçeyi hemen kaldırır (yama yok); sub 'lat' taşır."""
    eng, fc, sent = _engine(tmp_path)
    eng.settings.update({"style": {"placement": "fixed"}})

    async def senaryo():
        eng.loop = asyncio.get_running_loop()
        now = eng.loop.time()
        await eng.handle([("sub", "Go!", "main", {}, (now - 0.4, now - 0.1))])
        await eng.handle([("spec", "Run, now.", "main", None)])
        await eng.handle([("spec", "Run, now!", "main", None)])  # ekranda bir şey yok: ikinci clear gitmez
    asyncio.run(senaryo())
    assert [m["type"] for m in sent] == ["sub", "clear"] and eng.last_sub is None
    lat = sent[0]["lat"]
    assert lat["stable"] == 300 and lat["req"] is not None and 400 <= lat["req"] <= lat["resp"] <= lat["pub"]
    assert eng.state()["lat_n"] == 1 and eng.state()["lat"]["stable"] == 300
