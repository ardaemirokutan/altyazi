"""OCR metni: gürültü süzme, konuşmacı ayırma, kararlılık (daktilo, titreme, temizleme)."""
import re
import statistics

from rapidfuzz import fuzz

SIMILAR = 88  # fuzz.ratio: bu ve üstü aynı satırın OCR titremesi sayılır
PARTIAL_MS = 300  # cümle bitmiş görünüyorsa bekleme (CouchSubs PartialWaitMs)
CLEAR_MS = 500
COVER_CLEAR_MS = 800  # sözleşme v4: cover modunda OCR kaçırma toleransı (yama erken sönmesin)
FAR_GAP = 0.8  # sözleşme v4: altyazıdan dikey aralığı bu kadar satır yüksekliğini aşan öbek altyazı sayılmaz
BUBBLE_GAP = 1.3  # ardışık satır merkezleri yüksekliğin bu katından yakınsa aynı balon (olcum/: içi ~0.9, arası ~1.6)  # metin bu kadar yoksa "clear" (tek kare OCR kaçırması titretmesin)
_END = re.compile(r"""[.!?…"'”)\]]$""")
_SPEAKER = re.compile(r"^([A-Z][a-z]+|[A-Z]{2,}(?: [A-Z]{2,})?)\s*:\s*(\S.*)$", re.S)
# OCR büyük harf adda I/O'yu küçük okuyabilir: 'LUClA:', 'JASoN:', 'JAsoN:' (en az iki büyük harf; büyüğüyle aynı
# biçimli küçükler (c o s u v w x z) ve 'l' serbest, başka küçük harf en çok bir)
_SPEAKER_OCR = re.compile(r"^((?=[A-Za-z]*[A-Z][A-Za-z]*[A-Z])(?![A-Za-z]*[abd-kmnp-rty][A-Za-z]*[abd-kmnp-rty])[A-Za-z]{3,})\s*:\s*(\S.*)$", re.S)
_EDGE_JUNK = " |_~`*•·=<>[]{}"
# 'Wait: what?' gibi cümleler konuşmacı sanılmasın
_NOT_NAMES = {"wait", "look", "listen", "hey", "okay", "ok", "well", "now", "so", "yes", "no", "note", "tip",
              "warning", "objective", "remember", "what", "why", "how", "who", "where", "when", "question",
              "answer", "translation", "spanish", "english", "update", "hint", "reminder", "fine", "right"}


_IGNORE = ()  # etkin profilin "yok say" listesi (set_ignore); satır tümüyle eşleşirse süzülür


def set_ignore(items):
    """Sözleşme v8: düz metin, büyük/küçük harf duyarsız, tüm satır eşleşmesi; '*' joker. Regex yok (ReDoS olmasın)."""
    global _IGNORE
    new = (" ".join(x.split()).strip(_EDGE_JUNK.replace("*", "")).casefold() for x in items)
    _IGNORE = tuple(p for p in new if p.strip("*"))  # yalnız '*' her şeyi yutardı


def _glob(pat: str, s: str) -> bool:
    parts = pat.split("*")
    if len(parts) == 1:
        return pat == s
    if not s.startswith(parts[0]) or not s[len(parts[0]):].endswith(parts[-1]) or len(s) < len(parts[0]) + len(parts[-1]):
        return False
    pos = len(parts[0])
    end = len(s) - len(parts[-1])
    for mid in parts[1:-1]:  # sırayla ilk bulunan: geri izleme yok, doğrusal
        pos = s.find(mid, pos, end)
        if pos < 0:
            return False
        pos += len(mid)
    return True


def clean_line(text: str, score: float = 1.0) -> str:
    """Tek OCR satırını temizler; çöpse "" döner (ör. 'E07', '|', düşük güven)."""
    t = " ".join(text.split()).strip(_EDGE_JUNK)
    letters = sum(c.isalpha() for c in t)
    if score < 0.6 or letters < 2:
        return ""
    if len(t) <= 4 and any(c.isdigit() for c in t):  # 'E07' gibi HUD/sayaç parçası
        return ""
    if _IGNORE and any(_glob(p, t.casefold()) for p in _IGNORE):
        return ""
    return t


def clean_text(lines) -> str:
    """lines: [(metin, güven)] ya da [metin]. Temiz satırları '\n' ile birleştirir."""
    out = []
    for ln in lines:
        txt, sc = (ln, 1.0) if isinstance(ln, str) else ln
        c = clean_line(txt, sc)
        if c:
            out.append(c)
    return "\n".join(out)


def split_speaker(text: str):
    """'LUCIA: Hey' / 'Lucia: Hey' -> ('Lucia', 'Hey'). Yoksa (None, text)."""
    m = _SPEAKER.match(text)
    name = m.group(1).title() if m else ""
    if not m and (m := _SPEAKER_OCR.match(text)):
        name = m.group(1).replace("l", "I").title()  # büyük harf adda küçük 'l' = 'I'
    if not m or name.lower() in _NOT_NAMES:
        return None, text
    return name, m.group(2)


# çevrilmeyecek metin: ilk gerçek GTA VI denemesi (2026-12-06, data/cache.db) tabela/HUD/menü/kırpık parçaları
# çevirip ekranı kapatıyordu
_TR_UNIQUE, _TR_SHARED = set("ğşıİĞŞ"), set("çöüÇÖÜ")  # Almanca 'über' tek başına Türkçe sayılmasın
_TR_WORD = re.compile(r"\b(?:oyun\w*|i[cç]in|arkada[sş]\w*|de[gğ]il)\b", re.I)  # PS5 sistem metni (OCR ş->s okur)
_MENU = re.compile(r"\(\d{1,3}%\)|\bautosave\b|\bunsaved progress\b", re.I)  # duraklatma/kayıt ekranı
_ROAD = re.compile(r"\bNEXT (?:RIGHT|LEFT)\b|\b\d+ (?:NORTH|SOUTH|EAST|WEST)\b|^\d+(?:[.,]\d+)? ?(?:m|km|ft|mi)$")
_CUT = re.compile(r"(?:^|\s)[b-hj-z](?:[.,!?…]|$)", re.M)  # kenardan kesik tek harf: 'Trashed my o.'


def untranslatable(text: str, main: bool = True) -> bool:
    """Çevrilmeyecek OCR metni: zaten Türkçe, menü/kayıt ekranı, yol tabelası, kırpık parça. Ana alan dışında
    (telefon, ek bölge) ayrıca küçük harfle başlayan balon parçası ve kısa BÜYÜK HARF tabela/HUD (≤3 kelime)."""
    body = split_speaker(text)[1].strip()
    if not body:
        return False
    tr = sum(2 for c in body if c in _TR_UNIQUE) + sum(c in _TR_SHARED for c in body)
    if tr >= 3 or _TR_WORD.search(body) or _MENU.search(body) or _ROAD.search(body) or _CUT.search(body):
        return True
    words = body.split()
    if body[0].islower() and (len(words) == 1 or not main):  # ana alanda çok kelimeli küçük harf gerçek diyalog
        return True
    return not main and body.isupper() and len(words) <= 3 and not re.search(r"[.?]", body)


def subtitle_rows(rows) -> list:
    """OCR satırlarından (yukarıdan aşağı, kutulu) altyazı öbeği: temiz satırlar dikey aralığa göre öbeklenir,
    en alttaki bitişik öbek seçilir: altyazı alt kenara çapalıdır, görev/tabela yazısı üstte kalır. Alan ölçütü kısa
    altyazıyı ('No.') uzun tabelaya ('Lose the cops.') kaptırıyordu (e2e 2026-12-05)."""
    rows = [r for r in rows if clean_line(r[2], r[3])]
    if len(rows) < 2:
        return rows
    lh = statistics.median(r[4][3] - r[4][1] for r in rows)
    groups = [[rows[0]]]
    for prev, r in zip(rows, rows[1:]):
        if r[4][1] - prev[4][3] > FAR_GAP * lh:
            groups.append([])
        groups[-1].append(r)
    return groups[-1]


SIGN_LH = 2.0  # sözleşme v5: öğrenilmiş tabandan bu kadar satır yüksekliği yukarıda biten öbek tabeladır
BASE_MIN, BASE_N = 3, 9  # taban en az bu kadar altyazıdan öğrenilir, son BASE_N altyazının ortancası
FALLBACK_BOTTOM = 0.45  # öğrenme yokken: öbeğin alt kenarı bölgenin alt %45'inde olmalı


class SubtitleBase:
    """Sözleşme v5 "yalnız tabela": altyazı tabanını (yayınlanan altyazıların alt kenarı, tam kare pikseli) öğrenir;
    tabana inmeyen öbek (altyazı yokken ekranda kalan görev/tabela yazısı) altyazı sayılmaz."""

    def __init__(self):
        self.bottoms = []

    def pick(self, rows, oy: int, crop_h: int) -> list:
        """rows: subtitle_rows çıktısı (kırpıntı pikseli); oy: bölgenin karedeki üst kenarı. Tabelaysa []."""
        if not rows:
            return rows
        bottom = max(r[4][3] for r in rows)
        if len(self.bottoms) < BASE_MIN:
            return rows if bottom >= (1 - FALLBACK_BOTTOM) * crop_h else []
        lh = statistics.median(r[4][3] - r[4][1] for r in rows)
        # alt kenar tabandan 2 line_h'den yukarıdaysa öbek tabanı da kesmez (sözleşmedeki örtüşme koşulu)
        return [] if oy + bottom < statistics.median(self.bottoms) - SIGN_LH * lh else rows

    def learn(self, rows, oy: int):
        if rows:
            self.bottoms = (self.bottoms + [oy + max(r[4][3] for r in rows)])[-BASE_N:]


def looks_complete(text: str) -> bool:
    return bool(_END.search(text))


def similar(a: str, b: str) -> bool:
    return fuzz.ratio(a, b) >= SIMILAR


class Stabilizer:
    """Kare kare gelen metni kararlı altyazı olaylarına çevirir.

    feed() -> [("sub", metin)] | [("clear", None)] | [] ; cover modunda önce ("cover", metin) gelebilir
    - Yeni metin wait_ms (bitmiş cümlede PARTIAL_MS) boyunca benzer kalınca kabul.
    - Metin uzuyorsa (daktilo) sayaç sıfırlanır; kısmi hal gönderilmez.
    - Gösterilene benzeyen OCR titremesi yeni altyazı üretmez.
    """

    def __init__(self, wait_ms: int = 800):
        self.wait = wait_ms / 1000
        self.shown = None
        self.cand = None
        self.since = 0.0
        self.variants = {}
        self.empty_since = None
        self.cover = False  # sözleşme v4: yeni metin ilk karede ("cover", metin) üretir
        self.covered = None
        self.confirm = False  # sözleşme v9 (kutu yaması): yeni metin art arda 2 karede görülmeden yama almaz
        self._last = None  # önceki karenin metni (confirm için)

    @staticmethod
    def _same(text, ref):
        """OCR titremesi ya da kısa son satırı kaçırılmış hal; daktiloyla uzayan metin aynı sayılmaz."""
        return bool(ref) and (similar(text, ref) or ref.startswith(text + "\n")) and len(text) <= len(ref) + 1

    def feed(self, text: str, t: float):
        prev, self._last = self._last, text or None
        if not text:
            self.cand = None
            if self.shown is None and self.covered is None:
                return []
            if self.empty_since is None:
                self.empty_since = t
            if t - self.empty_since >= (COVER_CLEAR_MS if self.cover else CLEAR_MS) / 1000:
                self.shown = self.covered = self.empty_since = None
                return [("clear", None)]
            return []
        self.empty_since = None
        out = []
        is_shown = self.shown and (similar(text, self.shown) or self.shown.startswith(text + "\n"))
        if self.cover and not self._same(text, self.covered):
            # daktiloyla uzayan metin ve gösterilenin varyantı aynı yamadır (aynı key; kutuyu main tazeler):
            # her karede yeni key yama fırtınası, gösterilen satırda da sub'sız yeni key (metni silinir) yapıyordu
            grow = self.covered and len(text) > len(self.covered) and similar(text[:len(self.covered)], self.covered)
            if grow or is_shown:
                self.covered = text
            # kutu: küçük harfsiz tek karelik metin (plaka/HUD/tabela OCR'ı her karede farklı) koyu kutu yakıp
            # söndürmesin; diyalog (küçük harfli) ilk karede kapanır (kayit2: bekletmek her satırda +1 kare açık bıraktı)
            elif not self.confirm or any(c.islower() for c in text) or self._same(text, prev):
                out.append(("cover", text))
                self.covered = text
        # gösterilenin titremesi ya da kısa son satırı kaçırılmış hali yeni altyazı değildir
        if is_shown:
            self.cand = None
            return out
        # kısa son satırın ara sıra kaçırılması ('Come on, do\nit!' / 'Come on, do') aynı adayın varyantı
        if self.cand and (similar(text, self.cand) or self.cand.startswith(text + "\n")) \
                and len(text) <= len(self.cand) + 1:
            self.variants[text] = self.variants.get(text, 0) + 1
        else:  # yeni metin ya da daktiloyla uzayan metin: sayaç baştan
            self.cand, self.since, self.variants = text, t, {text: 1}
        need = PARTIAL_MS / 1000 if looks_complete(text) else self.wait
        if t - self.since + 1e-9 < need:
            return out
        best = max(self.variants, key=lambda v: (self.variants[v], len(v)))
        # OCR bazı karelerde kısa son satırı ("it!") kaçırır: tam hali de görüldüyse eksik hal yayınlanmaz
        best = max((v for v in self.variants if v.startswith(best + "\n")), key=len, default=best)
        self.shown, self.cand = best, None
        return out + [("sub", best)]


def bubbles(rows) -> list:
    """Telefon: OCR satırlarını balonlara toplar -> [(metin, [satırlar])]; balon içi satır aralığı dar."""
    out, last = [], None
    # aralık ölçüsü tüm satırların ortanca yüksekliği: şerit OCR'ı tek satırı 20 ya da 40 px okuyabiliyor (tam OCR
    # ~30), satırın kendi yüksekliği balonları birleştiriyor ya da bölüyordu (olcum/, 2026-12-06)
    lh = statistics.median(r[1] for r in rows) if rows else 0
    for row in rows:
        yc, h, txt, sc, box = row
        c = clean_line(txt, sc)
        if not c:
            last = None
            continue
        # aynı balon: satır aralığı dar ve sol kenar hizalı (gönderen/alan balonları farklı hizada)
        if last is not None and yc - last[0] < lh * BUBBLE_GAP and abs(box[0] - last[1]) < h * 0.4:
            out[-1] = (out[-1][0] + " " + c, out[-1][1] + [row])
        else:
            out.append((c, [row]))
        last = (yc, box[0])
    return out


class PhoneTracker:
    """Telefon alanı (sözleşme v5): balonlar kareler arası metin eşleşmesiyle izlenir, her balon bir key alır.

    feed([(metin, satırlar)], t) -> [(olay, metin, key, satırlar)]
    - ("cover", metin, key, satırlar): yeni balon ya da kayan balon (aynı key, yeni yer).
    - ("sub", metin, key, satırlar): balon wait (bitmiş cümlede PARTIAL_MS) boyunca göründü; key başına bir kez
      (telefon kapanıp açılınca aynı mesaj yeni key alır, yeniden çevrilir: önbellekten gelir).
    - ("clear", None, key, None): balon kayboldu; eski yerini başka balon aldıysa (kaydırma) hemen, yoksa CLEAR_MS sonra.
    - Son balon da gidince ayrıca ("clear", None, None, None) (alan boşaldı, sözleşme v2).
    """

    def __init__(self, wait_ms: int = 800):
        self.wait = wait_ms / 1000
        self.live = {}  # key -> {"text", "box": TV'deki yamanın yeri (son cover), "since", "seen", "sent", "sent_text"}
        self.n = 0

    @staticmethod
    def _box(rows):
        return (min(r[4][0] for r in rows), min(r[4][1] for r in rows),
                max(r[4][2] for r in rows), max(r[4][3] for r in rows))

    @staticmethod
    def _match(a, b):
        # alan kenarından taşan balonun OCR'ı kısalır: içerme de aynı balon
        return similar(a, b) or (min(len(a), len(b)) >= 8 and (a in b or b in a))

    def feed(self, bubs, t: float):
        out, free, boxes = [], dict(self.live), []
        for text, rows in bubs:
            box, h = self._box(rows), statistics.median(r[1] for r in rows)
            boxes.append(box)
            cands = [k for k, b in free.items() if self._match(text, b["text"])]
            if cands:  # aynı metinli iki balondan en yakını
                k = min(cands, key=lambda k: abs(free[k]["box"][1] - box[1]))
                b = free.pop(k)
                if not similar(text, b["text"]):
                    b["since"] = t
                # kenardan kırpık balon çevrildikten sonra tam göründü: kararlı olunca aynı key ile yeniden çevrilir
                if b["sent"] and len(text) > len(b["sent_text"]) + 3 and not similar(text, b["sent_text"]):
                    b["sent"], b["since"] = False, t
                if max(abs(p - q) for p, q in zip(box, b["box"])) > h * 0.25:  # kaydı: yama yeni yere
                    b["box"] = box
                    out.append(("cover", text, k, rows))
                b.update(text=text, seen=t)
            else:
                self.n += 1
                k = self.n
                b = self.live[k] = {"text": text, "box": box, "since": t, "seen": t, "sent": False}
                out.append(("cover", text, k, rows))
            if not b["sent"] and t - b["since"] + 1e-9 >= (PARTIAL_MS / 1000 if looks_complete(text) else self.wait):
                b["sent"] = True
                # kaymada alttaki balonla bir kare birleşip ("A B") kırpık kuralıyla açılan balon A'ya döndüyse çift olur
                if not similar(text, b.get("sent_text", "")):
                    b["sent_text"] = text
                    out.append(("sub", text, k, rows))
        for k, b in free.items():
            x0, y0, x1, y1 = b["box"]
            taken = any(x0 < c[2] and c[0] < x1 and y0 < c[3] and c[1] < y1 for c in boxes)
            if taken or t - b["seen"] >= CLEAR_MS / 1000:
                del self.live[k]
                out.append(("clear", None, k, None))
        if free and not self.live and out and out[-1][0] == "clear":
            out.append(("clear", None, None, None))
        return out
