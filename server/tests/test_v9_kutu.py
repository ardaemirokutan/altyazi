"""Sözleşme v9: Kapat yaması "kutu" (sabit koyu kutu, varsayılan) | "oyun" (eski renk taklidi); titreme kuralları."""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from main import Engine, _moved
from settings import Settings
from test_e2e import ocr
from textproc import Stabilizer


def kutu_stab():
    s = Stabilizer(800)
    s.cover = s.confirm = True
    return s


def test_kucuk_harfsiz_tek_karelik_metin_kutu_almaz():
    st = kutu_stab()
    # plaka/tabela OCR'ı her karede farklı: hiç yama yok
    assert [e for i, x in enumerate(["EM6 92B", "ANTIDOPE 4365", "KZ"]) for e in st.feed(x, i / 6)] == []
    assert st.feed("NO WAY!", 0.5) == []  # küçük harfsiz: ilk kare onay bekler
    assert st.feed("NO WAY!", 0.67) == [("cover", "NO WAY!")]  # 2. kare: yama
    a = "We drive to the docks."
    assert st.feed(a, 1.5) == [("cover", a)]  # diyalog: ilk karede


def test_kutu_moved_yalniz_buyume_ve_kayma():
    g = {"box": {"left": .4, "top": .88, "right": .6, "bottom": .91}, "line_h": .03, "rows": [1], "cover": "#000000"}
    renk = {**g, "cover": "#FFFFFF"}
    kucuk = {**g, "box": {"left": .41, "top": .885, "right": .59, "bottom": .905}, "rows": []}
    titrek = {**g, "box": {"left": .397, "top": .879, "right": .603, "bottom": .912}}
    buyuk = {**g, "box": {"left": .35, "top": .88, "right": .65, "bottom": .91}}
    kayma = {**g, "box": {"left": .4, "top": .80, "right": .6, "bottom": .83}}
    assert not any(_moved(g, x, True) for x in (renk, kucuk, titrek))
    assert _moved(g, buyuk, True) and _moved(g, kayma, True)
    assert _moved(g, renk) and _moved(g, kucuk)  # oyun yaması: eski kural


def _kare(bg):
    img = Image.new("RGB", (1280, 720), bg)
    ImageDraw.Draw(img).text((420, 630), "Hey, babe, what you doing?", font=ImageFont.load_default(size=30),
                             fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    return np.array(img)[:, :, ::-1].copy()


def test_kutuda_zemin_degisince_yama_tazelenmez(tmp_path):
    eng = Engine(tmp_path, ocr=ocr())
    assert eng.settings["style"]["patch"] == "kutu"
    ev = [e for i in range(3) for e in eng.process_frame(_kare((40, 60, 40)), i / 6)]
    ev += [e for i in range(3, 6) for e in eng.process_frame(_kare((200, 120, 60)), i / 6)]
    cov = [e for e in ev if e[0] == "cover"]
    assert len(cov) == 1 and cov[0][3]["key"] == 1
    assert [e[0] for e in ev if e[0] in ("cover", "sub")] == ["cover", "sub"]


def test_patch_ayari_dogrulama(tmp_path):
    s = Settings(tmp_path)
    assert s["style"]["patch"] == "kutu"
    s.update({"style": {"patch": "oyun"}})
    assert Settings(tmp_path)["style"]["patch"] == "oyun"
    with pytest.raises(ValueError):
        s.update({"style": {"patch": "mor"}})


def test_onaysiz_tek_kare_etkin_kutuyu_tasimaz(tmp_path):
    eng = Engine(tmp_path, ocr=ocr())

    def kare(metin, y, boyut):
        img = Image.new("RGB", (1280, 720), (40, 60, 40))
        ImageDraw.Draw(img).text((300, y), metin, font=ImageFont.load_default(size=boyut), fill=(255, 255, 255),
                                 stroke_width=2, stroke_fill=(0, 0, 0))
        return np.array(img)[:, :, ::-1].copy()
    ev = [e for i in range(3) for e in eng.process_frame(kare("Hey, babe, what you doing?", 630, 30), i / 6)]
    n = len([e for e in ev if e[0] == "cover"])
    assert n == 1
    # küçük harfsiz, onaylanmamış tek kare (HUD/tabela): kutu aynı key ile taşınıp büyütülmemeli
    ev = eng.process_frame(kare("OBJECTIVE UPDATED NOW PLEASE", 600, 50), 0.5)
    assert [e for e in ev if e[0] == "cover"] == []
