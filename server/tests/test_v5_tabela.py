"""Sözleşme v5 "yalnız tabela": öğrenilmiş altyazı tabanının uzağındaki öbek altyazı sayılmaz."""
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from main import Engine
from test_e2e import ocr
from textproc import SubtitleBase

OY, CROP_H = 518, 166  # varsayılan bölge (top .72, bottom .95) 720p'de


def _row(y0, y1, txt="Go to the docks."):
    return ((y0 + y1) / 2, y1 - y0, txt, 0.95, (100, y0, 400, y1))


def test_ogrenme_yokken_bolgenin_alt_yuzde_45i():
    b = SubtitleBase()
    tabela, altyazi = [_row(4, 30)], [_row(120, 150)]
    assert b.pick(tabela, OY, CROP_H) == []
    assert b.pick(altyazi, OY, CROP_H) == altyazi


def test_ogrenilmis_taban_2_satir_yukarisi_tabela():
    b = SubtitleBase()
    for _ in range(3):
        b.learn([_row(120, 150)], OY)  # taban 518 + 150
    assert b.pick([_row(50, 80)], OY, CROP_H) == []  # alt kenar 70 px = 2 satırdan (60 px) yukarıda
    ust = [_row(90, 120)]  # 1 satır yukarıda (çok satırlı altyazının daktiloyla ilk satırı)
    assert b.pick(ust, OY, CROP_H) == ust
    # taban öğrenilince bölgenin üst yarısındaki altyazı da kabul (alt %45 kuralı artık uygulanmaz)
    b2 = SubtitleBase()
    for _ in range(3):
        b2.learn([_row(30, 60)], OY)
    assert b2.pick([_row(30, 60)], OY, CROP_H) == [_row(30, 60)]


def _kare(tabela=None, altyazi=None):
    img = Image.new("RGB", (1280, 720), (52, 78, 41))
    d = ImageDraw.Draw(img)
    if tabela:
        d.text((300, 522), tabela, font=ImageFont.load_default(size=22), fill=(255, 220, 80))
    if altyazi:
        d.text((420, 630), altyazi, font=ImageFont.load_default(size=30), fill=(255, 255, 255),
               stroke_width=2, stroke_fill=(0, 0, 0))
    return np.array(img)[:, :, ::-1].copy()


def test_altyazisiz_tabela_cevrilmez_kapatilmaz(tmp_path):
    eng = Engine(tmp_path, ocr=ocr())
    eng.settings.update({"style": {"placement": "cover"}})
    yalniz = _kare(tabela="Go to the Vice City docks.")
    assert [e for i in range(6) for e in eng.process_frame(yalniz, i / 6)] == []
    # altyazılar tabanı öğretir; sonra tabela yine tek başına kalınca olay yok
    t = 1.0
    for s in ("Hey, babe, what you doing?", "We drive to the docks.", "Nobody talks to the cops."):
        for _ in range(6):
            eng.process_frame(_kare(altyazi=s), t)
            t += 1 / 6
    assert len(eng.sub_base.bottoms) == 3
    ev = [e for i in range(12) for e in eng.process_frame(yalniz, t + i / 6)]
    assert [e[0] for e in ev] == ["clear"]  # yalnız son altyazının kalkması; tabela için cover/sub yok
