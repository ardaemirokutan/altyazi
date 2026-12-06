"""Telefon OCR'ı kayan sohbette yalnız yeni şeridi okur (ocr.Ocr scroll=True). Sahte OCR motoru; ağ yok."""
from types import SimpleNamespace

import numpy as np

import ocr

H, W = 370, 270


class Motor:
    """Her çağrıda görüntü yüksekliğini kaydeder; verilen (y0, y1, metin) kutularını o görüntüde bulur gibi döner."""

    def __init__(self):
        self.calls, self.lines = [], []

    def __call__(self, img):
        self.calls.append(img.shape[0])
        y0 = H - img.shape[0]  # şerit hep altta (yukarı kayma); tam kare için 0
        bs, ts = [], []
        for a, b, t in self.lines:
            if a >= y0 and b <= H:
                bs.append([[20, a - y0], [200, a - y0], [200, b - y0], [20, b - y0]])
                ts.append(t)
        return SimpleNamespace(boxes=np.array(bs, float), txts=tuple(ts), scores=tuple(1.0 for _ in ts))


def kare(rng, blocks):
    img = np.zeros((H, W, 3), np.uint8)
    for a, b in blocks:
        img[a:b, 20:200] = rng.integers(60, 255, (b - a, 180, 1), dtype=np.uint8)  # yazı gibi dokulu balon
    return img


def test_kayan_sohbet_yalniz_yeni_serit_okunur_durunca_bir_kez_tam_okunur():
    rng = np.random.default_rng(1)
    o = ocr.Ocr(scroll=True)
    o.engine = m = Motor()
    m.lines = [(100, 130, "a"), (160, 190, "b"), (220, 250, "c")]
    f1 = kare(rng, [(100, 130), (160, 190), (220, 250)])
    o.read(f1)
    assert m.calls == [H] and [r[2] for r in o.rows] == ["a", "b", "c"]
    # sohbet 30 px yukarı kaydı, altta yeni balon: eski satırlar kaydırılır, yalnız alt şerit OCR'lanır
    f2 = np.zeros_like(f1)
    f2[:H - 30] = f1[30:]
    f2[300:330, 20:200] = rng.integers(60, 255, (30, 180, 1), dtype=np.uint8)
    m.lines = [(70, 100, "a"), (130, 160, "b"), (190, 220, "c"), (300, 330, "d")]
    o.read(f2)
    assert m.calls[1] < H // 2  # şerit
    assert [(r[2], r[4][1]) for r in o.rows] == [("a", 70), ("b", 130), ("c", 190), ("d", 300)]
    # sohbet durdu, yalnız bölge kenarındaki oyun zemini oynuyor: kaymadan türetilmiş satırlar bir kez tam okunur
    f3 = f2.copy()
    f3[:, :5] = rng.integers(0, 255, (H, 5, 3), dtype=np.uint8)
    o.read(f3)
    assert m.calls[2] == H
    # sonra kenar oynamaya devam etse de OCR yok
    f4 = f2.copy()
    f4[:, :5] = rng.integers(0, 255, (H, 5, 3), dtype=np.uint8)
    o.read(f4)
    assert len(m.calls) == 3 and [r[2] for r in o.rows] == ["a", "b", "c", "d"]


def test_kayma_aciklamiyorsa_tam_ocr():
    rng = np.random.default_rng(2)
    o = ocr.Ocr(scroll=True)
    o.engine = m = Motor()
    m.lines = [(100, 130, "a")]
    o.read(kare(rng, [(100, 130)]))
    m.lines = [(40, 70, "x"), (200, 230, "y")]
    o.read(kare(rng, [(40, 70), (200, 230)]))  # içerik tamamen değişti (telefon başka sohbete geçti)
    assert m.calls == [H, H] and [r[2] for r in o.rows] == ["x", "y"]


def test_ana_alan_kayma_kullanmaz():
    rng = np.random.default_rng(3)
    o = ocr.Ocr()
    o.engine = m = Motor()
    m.lines = [(100, 130, "a")]
    f1 = kare(rng, [(100, 130)])
    o.read(f1)
    f2 = np.zeros_like(f1)
    f2[:H - 30] = f1[30:]
    o.read(f2)
    assert m.calls == [H, H]
