"""RapidOCR: yalnız altyazı bölgesi okunur. Bölge değişmediyse önceki sonuç kullanılır."""
import time

import cv2
import numpy as np
from rapidocr import RapidOCR

# limit_type max: varsayılan 'min' şeridi 736px yüksekliğe büyütüp 1.3 sn sürüyordu; böyle ~0.2 sn
OCR_PARAMS = {
    "Global.use_cls": False,
    "Global.log_level": "error",
    "Det.limit_type": "max",
    "Det.limit_side_len": 960,
    # varsayılan (tüm çekirdekler) yük altında yavaş: şeritte 217 ms -> 4 iş parçacığıyla 86 ms (olcum/, 2026-12-05)
    # 3/2'ye inmek CPU'yu %21/%49 düşürür ama atlanan kare ve telefon kayma gecikmesi kötüleşir (olcum/ayar2_cikti, 2026-12-06)
    "EngineConfig.onnxruntime.intra_op_num_threads": 4,
    # toplu tanımada kısa satır ("it!") uzun satırın genişliğine doldurulup "t!" okunuyordu (olcum/, 2026-12-05)
    "Rec.rec_batch_num": 1,
}
# küçültülmüş gri şeritte 20 üstü değişen piksel oranı bunun altındaysa aynı görüntü.
# Ortalama fark kullanılmaz: kısa bir "Hey." şeridin ortalamasını neredeyse oynatmıyor.
SAME_FRAME_RATIO = 0.0005


def crop_region(frame: np.ndarray, region: dict) -> np.ndarray:
    h, w = frame.shape[:2]
    y0, y1 = int(region["top"] * h), int(region["bottom"] * h)
    x0, x1 = int(region["left"] * w), int(region["right"] * w)
    return frame[y0:y1, x0:x1]


class Ocr:
    def __init__(self, scroll: bool = False, engine=None):
        self.engine = engine or RapidOCR(params=OCR_PARAMS)  # ek bölgeler motoru paylaşır (bellek); önbellek ayrı
        self._prev = None
        self._prev_lines = []
        self.rows = []  # son okumanın satırları: (y merkez, yükseklik, metin, güven); telefon balonları için
        self.last_ms = 0.0
        self.scroll = scroll  # telefon: kayan sohbette yalnız yeni açılan şerit okunur
        self._gray = None
        self._fresh = True  # satırlar tam OCR'dan mı (kaymayla türetildiyse görüntü durunca bir kez tam okunur)

    def read(self, crop: np.ndarray):
        """-> [(satır metni, güven)] yukarıdan aşağı; aynı satırdaki kutular birleşir."""
        if crop.shape[0] < 8 or crop.shape[1] < 8:  # 1/4 ölçekte boş kalır
            self.rows = []
            return []
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, None, fx=0.25, fy=0.25)
        same = self._prev is not None and self._prev.shape == small.shape \
            and np.count_nonzero(cv2.absdiff(small, self._prev) > 20) <= small.size * SAME_FRAME_RATIO
        if same and self._fresh:
            return self._prev_lines
        t0 = time.perf_counter()
        rows = None if same or not self.scroll else self._scrolled(crop, gray)
        self._fresh = rows is None or (rows is self.rows and self._fresh)
        if rows is None:
            r = self.engine(crop)
            rows = _group_lines(r.boxes, r.txts, r.scores) if r.txts else []
        self.last_ms = (time.perf_counter() - t0) * 1000
        self.rows = rows
        lines = [(t, sc) for _, _, t, sc, _ in self.rows]
        self._prev, self._prev_lines, self._gray = small, lines, gray
        return lines

    def _scrolled(self, crop, gray):
        """Kayan sohbet: önceki kare dikey dy kaydırılınca bu kareyle örtüşüyorsa önceki satırlar dy kaydırılır,
        yalnız değişen şerit (yeni gelen balon) OCR'lanır. Değilse None (tam OCR)."""
        p = self._gray
        if p is None or p.shape != gray.shape or not self.rows:
            return None
        h = gray.shape[0]
        a, b = h // 4, h * 5 // 8  # şablon: önceki karenin orta bandı (yeni balon kenardan girer)
        dy = int(np.argmin(cv2.matchTemplate(gray, p[a:b], cv2.TM_SQDIFF_NORMED))) - a
        # bu karede, kaydırılmış önceki kareden farklı satırlar (örtüşmeyen kenar şeridi de değişmiş sayılır).
        # Satırın %6'sından azı değişmişse aynı: bölge kenarındaki oyun zemini her karede oynuyor (olcum/, 2026-12-06)
        changed = np.ones(h, bool)
        lo, hi = max(0, dy), h + min(0, dy)
        changed[lo:hi] = (cv2.absdiff(gray[lo:hi], p[lo - dy:hi - dy]) > 30).sum(1) > max(2, gray.shape[1] * 0.06)
        idx = np.flatnonzero(changed)
        if not len(idx):  # (dy 0: kenar şeridi yok) kıpırdamayan sohbet; kaymayla türetilmiş satırlar bir kez tam okunur
            return self.rows if self._fresh else None
        # bir satır pay: kayan düz renkli balonun kayınca da aynı görünen kısmı yazının yarısını şeritten atıyordu
        pad = int(1.2 * max(r[4][3] - r[4][1] for r in self.rows))
        s0, s1 = max(0, int(idx[0]) - pad), min(h, int(idx[-1]) + 1 + pad)
        if s1 - s0 > h // 2:
            return None
        # kenardan taşan (kırpık) satır düşer
        keep = [(yc + dy, lh, t, sc, (x0, y0 + dy, x1, y1 + dy)) for yc, lh, t, sc, (x0, y0, x1, y1) in self.rows
                if y0 + dy >= 0 and y1 + dy <= h]
        while True:  # şeride değen satır şeritle birlikte yeniden okunur (şerit büyüdükçe yenileri değebilir)
            touch = [r for r in keep if s0 < r[4][3] and r[4][1] < s1]
            if not touch:
                break
            keep = [r for r in keep if r not in touch]
            s0, s1 = min([s0] + [int(r[4][1]) for r in touch]), max([s1] + [int(np.ceil(r[4][3])) for r in touch])
        if s1 - s0 > h // 2:
            return None
        if s1 - s0 >= 8:
            r = self.engine(crop[s0:s1])
            if r.txts:
                for yc, lh, t, sc, (x0, y0, x1, y1) in _group_lines(r.boxes, r.txts, r.scores):
                    keep.append((yc + s0, lh, t, sc, (x0, y0 + s0, x1, y1 + s0)))
        return sorted(keep, key=lambda r: r[0])


def _group_lines(boxes, txts, scores):
    """-> [(y merkez, yükseklik, metin, güven, (x0, y0, x1, y1))] yukarıdan aşağı, kırpma koordinatında."""
    items = sorted((float(np.mean(b[:, 1])), float(np.min(b[:, 0])), float(b[:, 1].max() - b[:, 1].min()), t, s, b)
                   for b, t, s in zip(np.asarray(boxes), txts, scores))
    rows = []
    for yc, x, hgt, t, s, b in items:
        if rows and abs(rows[-1][0] - yc) < hgt * 0.5:
            rows[-1][1].append((x, t, s, hgt, b))
        else:
            rows.append([yc, [(x, t, s, hgt, b)]])
    out = []
    for yc, parts in rows:
        parts.sort(key=lambda p: p[0])
        pts = np.concatenate([p[4] for p in parts])
        box = (float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max()))
        out.append((yc, parts[0][3], " ".join(p[1] for p in parts), min(p[2] for p in parts), box))
    return out


def _hex(c) -> str:
    return "#%02X%02X%02X" % tuple(int(v) for v in np.clip(c[::-1], 0, 255))  # BGR -> #RRGGBB


def _ink(px: np.ndarray, cover: np.ndarray):
    """Kutudaki yazının dolgu rengi. Zeminden ayrışan pikseller iki kümeye ayrılır (dolgu / kontur-kenar);
    zemine daha az değen küme dolgudur."""
    img = px.astype(np.float32)
    if img.size == 0:
        return None
    far = np.linalg.norm(img - cover, axis=2) > 60
    if far.sum() < 20:
        return None
    _, lab, cen = cv2.kmeans(img[far], 2, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0), 2,
                             cv2.KMEANS_PP_CENTERS)
    lab = lab.ravel()
    touch = cv2.dilate((~far).astype(np.uint8), np.ones((3, 3), np.uint8))[far].astype(bool)
    frac = [touch[lab == k].mean() if (lab == k).sum() >= 0.1 * len(lab) else 2 for k in (0, 1)]
    k = int(np.argmin(frac))
    ink = np.median(img[far][(lab == k) & ~touch] if ((lab == k) & ~touch).sum() >= 10 else cen[k:k + 1], axis=0)
    # açık zeminde açık dolgu zemine yakın kalıp far dışına düşer, kontur dolgu sanılır (#060200, e2e 2026-12-05).
    # TV Türkçeyi siyah konturla çizer: koyu dolgu zaten okunmaz, ölçülemedi sayılır (yazı beyaz, isim metin renginde).
    # shortcut: kontur-dolgu ayrımı yok; koyu yazılı (konturlu olmayan) bir oyun gelirse dolguyu konturla çevrili
    # piksellerden ölç (denenen yollar ve sonuçları: Mühendis raporu 2026-12-05).
    return None if ink.mean() < 60 else ink


def _tight(frame, x0, y0, x1, y1):
    """OCR kutusunu yazının keskin kenarlarına daraltır (yumuşak zemin, gradyan, parlak leke sayılmaz)."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    g = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
    edge = (np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)) + np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))) > 200
    # tek piksellik gürültü kenarları (parlak lekenin sınırı) düşer; yazı kenarı en az 2 px kalın
    edge = cv2.morphologyEx(edge.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)).astype(bool)
    rs = edge.sum(1)
    ys = np.flatnonzero(rs >= max(3, rs.max() * 0.01))  # %1: uzun satırda tek 'y' kuyruğu da sayılır
    if len(ys) < 3:
        return x0, y0, x1, y1
    xs = np.flatnonzero(edge[ys[0]:ys[-1] + 1].sum(0) >= 1)
    if len(xs) < 3:
        return x0, y0, x1, y1
    return x0 + xs[0], y0 + ys[0], x0 + xs[-1] + 1, y0 + ys[-1] + 1


def geometry(frame: np.ndarray, region: dict, rows, name_chars: int = 0):
    """Sözleşme v3/v4: İngilizce metnin tam karedeki kutusu, satır yüksekliği, örtme rengi, yazı ve isim rengi."""
    if not rows:
        return None
    h, w = frame.shape[:2]
    ox, oy = int(region["left"] * w), int(region["top"] * h)
    x0 = int(min(r[4][0] for r in rows)) + ox
    y0 = int(min(r[4][1] for r in rows)) + oy
    x1 = int(max(r[4][2] for r in rows)) + ox
    y1 = int(max(r[4][3] for r in rows)) + oy
    lh = float(np.median([r[4][3] - r[4][1] for r in rows]))
    pad = max(3, int(lh * 0.3))  # OCR kutusu metinden geniş; halka bunun da dışında

    def clip(a, b, c, d):
        return max(0, a), max(0, b), min(w, c), min(h, d)
    ix0, iy0, ix1, iy1 = clip(x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    ox0, oy0, ox1, oy1 = clip(x0 - 3 * pad, y0 - 3 * pad, x1 + 3 * pad, y1 + 3 * pad)
    mask = np.zeros((h, w), bool)
    mask[oy0:oy1, ox0:ox1] = True
    mask[iy0:iy1, ix0:ix1] = False
    cover = np.median(frame[mask], axis=0) if mask.any() else np.zeros(3)
    # OCR (det unclip) kutusu yazıdan ~1.5 kat yüksek: keskin kenarlara daralt
    tight = [_tight(frame, int(r[4][0]) + ox, int(r[4][1]) + oy, int(r[4][2]) + ox, int(r[4][3]) + oy)
             for r in rows]
    x0, y0 = min(b[0] for b in tight), min(b[1] for b in tight)
    x1, y1 = max(b[2] for b in tight), max(b[3] for b in tight)
    lh = float(np.median([b[3] - b[1] for b in tight]))
    name, body = None, frame[y0:y1, x0:x1]
    if name_chars and rows[0][2]:
        b0 = tight[0]
        nx1 = int(b0[0] + (b0[2] - b0[0]) * min(1.0, name_chars / len(rows[0][2])))
        nc = _ink(frame[b0[1]:b0[3], b0[0]:nx1], cover)
        # yazı rengi isim dışından ölçülür
        body = frame[tight[1][1]:y1, x0:x1] if len(tight) > 1 else frame[b0[1]:b0[3], nx1:b0[2]]
    text = _ink(body, cover)
    if name_chars and rows[0][2] and nc is not None and (text is None or np.linalg.norm(nc - text) > 60):
        name = _hex(nc)
    return {"box": {"left": round(x0 / w, 4), "top": round(y0 / h, 4), "right": round(x1 / w, 4),
                    "bottom": round(y1 / h, 4)},
            "line_h": round(lh / h, 4), "lines": len(rows), "cover": _hex(cover),
            "rows": [{"left": round(b[0] / w, 4), "top": round(b[1] / h, 4), "right": round(b[2] / w, 4),
                      "bottom": round(b[3] / h, 4)} for b in tight],
            "text_color": _hex(text) if text is not None else "#FFFFFF", "name_color": name}
