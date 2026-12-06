"""Sözleşme v5: telefon balon takibi (key, kayan cover, key'li clear, key'li sub). Ağa/API'ye istek yok."""
import asyncio

import numpy as np

import textproc
from main import Engine
from test_inceleme3 import Ceviri, Ocr


def balon(text, y, x=10):
    return (text, [(y + 10, 20, text, 1.0, (x, y, x + 150, y + 20))])


def test_kayan_sohbet_ayni_key_yeni_yer_ve_kaybolan_hemen_temizlenir():
    st = textproc.PhoneTracker(500)
    a, b = "Meet me at the docks.", "Bring the car."
    st.feed([balon(a, 200)], 0)
    out = st.feed([balon(a, 200)], 0.4)
    assert [e[:3] for e in out] == [("sub", a, 1)]
    # yeni mesaj altta, eski yukarı kaydı: aynı key ile yeni yerde cover
    out = st.feed([balon(a, 160), balon(b, 200)], 0.6)
    assert [e[:3] for e in out] == [("cover", a, 1), ("cover", b, 2)]
    assert out[0][3][0][4][1] == 160
    # titreme (yarım satır yüksekliğinden az kayma) yeni cover üretmez
    assert [e[:3] for e in st.feed([balon(a, 163), balon(b, 202)], 0.8)] == []
    # üçüncü mesaj: a alanın dışına çıktı, yerine b geldi -> a OCR kaçırma toleransı beklenmeden temizlenir
    out = st.feed([balon(b, 160), balon("Now.", 200)], 1.0)
    assert ("clear", None, 1, None) in out and ("cover", b, 2) in [e[:3] for e in out]


def test_ocr_kacirmasi_toleransli_alan_bosalinca_keysiz_clear():
    st = textproc.PhoneTracker(500)
    a = "Where are you?"
    st.feed([balon(a, 100)], 0)
    assert st.feed([], 0.3) == []  # tek kare kaçırma: yerini başka balon almadı, bekle
    assert st.feed([balon(a, 100)], 0.4)[0][:3] == ("sub", a, 1)
    assert st.feed([], 0.6) == []
    assert st.feed([], 0.95) == [("clear", None, 1, None), ("clear", None, None, None)]


def test_alan_kenarinda_kisalan_balon_ayni_key():
    st = textproc.PhoneTracker(500)
    a = "You promised me we would leave this whole life behind."
    st.feed([balon(a, 100)], 0)
    out = st.feed([balon("we would leave this whole life behind.", 60)], 0.2)
    assert [e[:3] for e in out] == [("cover", "we would leave this whole life behind.", 1)]


def motor(tmp_path, gecikme=0.0):
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Ceviri(gecikme=lambda src: gecikme), ocr=Ocr())
    sent = []

    async def bc(m):
        sent.append(m)
    eng.broadcast = bc
    return eng, sent


def kutu(top):
    return {"box": {"left": .7, "top": top, "right": .9, "bottom": top + .03}, "line_h": .03, "lines": 1,
            "cover": "#3A3C44", "rows": [], "text_color": "#FFFFFF", "name_color": None}


def test_sub_en_son_yerle_gider_kaybolan_balonun_cevirisi_yayinlanmaz(tmp_path):
    eng, sent = motor(tmp_path, gecikme=0.05)

    async def senaryo():
        await eng.handle([("cover", "Hi.", "phone", {**kutu(.5), "key": 1}),
                          ("cover", "Go.", "phone", {**kutu(.6), "key": 2})])
        s = asyncio.ensure_future(eng.handle([("sub", "Hi.", "phone", {**kutu(.5), "key": 1}),
                                              ("sub", "Go.", "phone", {**kutu(.6), "key": 2})]))
        await asyncio.sleep(0.01)  # çeviri beklenirken: 1 yukarı kaydı, 2 kayboldu
        await eng.handle([("cover", "Hi.", "phone", {**kutu(.4), "key": 1}), ("clear", None, "phone", {"key": 2})])
        await s
    asyncio.run(senaryo())
    subs = [m for m in sent if m["type"] == "sub"]
    assert len(subs) == 1 and subs[0]["key"] == 1 and subs[0]["box"]["top"] == .4 and subs[0]["tr"] == "HI."
    assert {"type": "clear", "area": "phone", "key": 2} in sent
    assert eng.phone_seq == 0  # tek balonun gitmesi diğerlerinin bekleyen çevirisini iptal etmez


def test_yeniden_acilan_telefon_gecmise_tekrar_yazilmaz(tmp_path):
    eng, sent = motor(tmp_path)

    async def senaryo():
        for key in (1, 2):
            await eng.handle([("cover", "Hi.", "phone", {**kutu(.5), "key": key}),
                              ("sub", "Hi.", "phone", {**kutu(.5), "key": key})])
    asyncio.run(senaryo())
    subs = [m for m in sent if m["type"] == "sub"]
    assert [m["key"] for m in subs] == [1, 2] and subs[0]["id"] == subs[1]["id"]
    assert len(eng.cache.history()) == 1


def test_process_frame_telefon_balonlari_key_ile(tmp_path):
    class TelOcr(Ocr):
        def read(self, img):
            self.n += 1
            self.rows = [(30, 20, "Meet me at the docks.", 1.0, (10, 20, 150, 40))]
            if self.n > 1:  # ikinci karede yeni balon: aynı karedeki sub'dan önce yaması gitmeli
                self.rows.append((70, 20, "Bring the car.", 1.0, (10, 60, 150, 80)))
            return []
    eng, _ = motor(tmp_path)
    eng._phone_ocr = TelOcr()
    eng.settings.update({"phone_region": {"top": .1, "bottom": .6, "left": .6, "right": .95}})
    frame = np.full((720, 1280, 3), 60, np.uint8)
    ev = eng.process_frame(frame, 0) + eng.process_frame(frame, 0.4)
    tel = [(k, g["key"]) for k, _, area, g in ev if area == "phone"]
    assert tel == [("cover", 1), ("cover", 2), ("sub", 1)]
    assert all(g["box"] for k, _, area, g in ev if area == "phone")


def test_cevrilemeyen_balonun_yamasi_silinir_kayinca_geri_gelmez(tmp_path):
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Ceviri(sonuc=lambda src: (None, "none")), ocr=Ocr())
    sent = []

    async def bc(m):
        sent.append(m)
    eng.broadcast = bc

    async def senaryo():
        await eng.handle([("cover", "Hi.", "phone", {**kutu(.5), "key": 1})])
        await eng.handle([("sub", "Hi.", "phone", {**kutu(.5), "key": 1})])
        await eng.handle([("cover", "Hi.", "phone", {**kutu(.4), "key": 1})])  # balon kaydı
    asyncio.run(senaryo())
    assert [m["type"] for m in sent] == ["cover", "clear"]
    assert sent[1] == {"type": "clear", "area": "phone", "key": 1}


def test_kirpik_balon_tam_gorununce_ayni_key_ile_yeniden_cevrilir():
    st = textproc.PhoneTracker(500)
    kisa, tam = "we would leave this whole life behind.", "You promised me we would leave this whole life behind."
    st.feed([balon(kisa, 100)], 0)
    assert [e[:3] for e in st.feed([balon(kisa, 100)], 0.3)] == [("sub", kisa, 1)]
    st.feed([balon(tam, 100)], 0.5)
    out = st.feed([balon(tam, 100)], 0.8)
    assert ("sub", tam, 1) in [e[:3] for e in out]
    # kırpık hal yeniden görünse de (kısa) tekrar çevrilmez
    assert [e for e in st.feed([balon(kisa, 100)], 1.0) + st.feed([balon(kisa, 100)], 1.5) if e[0] == "sub"] == []


def test_kaymada_alttaki_balonla_bir_kare_birlesen_balon_yeniden_gonderilmez():
    # olcum v5birlesim --tohum 2 --kare-ms 150, 163.5-164.2 sn: kayan yeni balonun OCR kutusu bir karede uzun
    # okununca bubbles() onu üstteki gönderilmiş balona kattı ("A B"); içerme kuralı aynı key'e bağladı, kırpık
    # kuralı gönderildi işaretini sildi, balon A'ya dönünce aynı metin ikinci kez gönderiliyordu (TV'de çift Türkçe)
    st = textproc.PhoneTracker(500)
    a, b = "Okay, yeah. Useful guy to know.", "You okay?"
    st.feed([balon(a, 100)], 0)
    assert [e[:3] for e in st.feed([balon(a, 100)], 0.3)] == [("sub", a, 1)]
    subs = [e[:3] for e in st.feed([balon(a + " " + b, 100)], 0.5)
            + st.feed([balon(a, 100), balon(b, 140)], 0.7)
            + st.feed([balon(a, 100), balon(b, 140)], 1.0)
            + st.feed([balon(a, 100), balon(b, 140)], 1.3) if e[0] == "sub"]
    assert subs == [("sub", b, 2)]


def test_serit_ocr_yanlis_kutu_yuksekligi_balonlari_birlestirmez_bolmez():
    # olcum v5birlesim 163.67 sn: şerit OCR'ı kayan "You okay?" satırını 40 px yüksek okudu (tam OCR 30-35);
    # balonlar arası 48 px < 1.3 x 40 olunca iki balon bir kare "A B" oluyordu (yanlış kutuyla cover)
    rows = [(254, 26, "Okay, yeah. Useful", 1.0, (25, 242, 190, 268)),
            (280, 30, "guy to know.", 1.0, (23, 265, 145, 295)),
            (328, 40, "You okay?", 1.0, (21, 308, 126, 348))]
    assert [b[0] for b in textproc.bubbles(rows)] == ["Okay, yeah. Useful guy to know.", "You okay?"]
    # olcum v5olc/tam 86.0 sn: aynı şerit satırı 20 px kısa okudu; komşu iki satırın küçüğü ölçü alınınca
    # balon içi 27 px aralık 1.3 x 20'yi aşıp tek balon ikiye bölünüyordu
    rows = [(209, 30, "out!", 1.0, (56, 194, 108, 224)),
            (257, 20, "I can't see shit from", 1.0, (25, 247, 209, 267)),
            (284, 27, "here.", 1.0, (22, 270, 80, 297))]
    assert [b[0] for b in textproc.bubbles(rows)] == ["out!", "I can't see shit from here."]


def test_telefon_alani_kapatilinca_yama_temizlenir(tmp_path):
    from fastapi.testclient import TestClient
    from main import create_app
    eng, sent = motor(tmp_path)
    eng.settings.update({"phone_region": {"top": .1, "bottom": .6, "left": .6, "right": .95}})
    eng.phone_stab.n = 1  # izleyici key 1'i üretmiş
    with TestClient(create_app(eng)) as c:
        c.portal.call(eng.handle, [("cover", "Hi.", "phone", {**kutu(.5), "key": 1})])
        seq = eng.phone_seq
        assert c.put("/api/settings", json={"phone_region": None}).status_code == 200
        assert {"type": "clear", "area": "phone"} in sent and eng.phone_seq == seq + 1 and not eng._phone_cover
        # yoldaki karenin eski key'li cover'ı yamayı geri getirmez
        n = len(sent)
        c.portal.call(eng.handle, [("cover", "Hi.", "phone", {**kutu(.5), "key": 1})])
        assert len(sent) == n
