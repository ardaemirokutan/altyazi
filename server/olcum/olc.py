"""Kalite ölçümü: uret.py videosunu gerçek boru hattından (ffmpeg -> OCR -> kararlılık -> yayın) geçirir.

python olcum/olc.py [--video olcum/cikti/gta.mp4] [--fps 4] [--wait 800] [--ceviri sahte|kimlik] [--spec 1] ...
Çeviri: "sahte" = gerçek Translator (önbellek, tek istek sırası, spekülatif) + Claude yerine tohumlu 600-900 ms
gecikmeli sahte istemci (API'ye istek gitmez); "kimlik" = çevirisiz (eski ölçüm). Zaman benzetimli: kare zamanı
videodan gelir, OCR süresi gerçekten ölçülür, OCR meşgulken gelen eski kareler atlanır; asyncio saati sanaldır
(çeviri beklemesi gerçekte beklenmez, zamanlayıcılar kendi anlarında çalışır).
Rapor: yakalama, doğruluk (1-CER), yanlış/çift gönderim, gecikme (zemin doğrusu başlangıcı -> yayın; sahte'de
çeviri dahil), API çağrısı ve boşa giden spekülatif çağrı oranı.
Sözleşme v4: "İngilizce açıkta kalma" = zemin doğrusu satır başlangıcından o satırın ilk cover mesajına süre
(cover'ı hiç gelmeyen satırda tüm süresi), "kapsanan süre oranı" = satırın ekranda kaldığı sürenin yama (ilk cover'ından
clear + 150 ms'ye dek) altında geçen kısmı. Tabela: uzak görev yazısı altyazıya sızdı mı (sub metni) / yamaya girdi mi
(cover kutusu tabela kutusuyla kesişiyor).
"""
import argparse
import asyncio
import json
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ocr  # noqa: E402
from ocr import Ocr  # noqa: E402
import source  # noqa: E402
import textproc  # noqa: E402
import main as main_mod  # noqa: E402
from main import Engine  # noqa: E402
from translate import Cache, Translator, build_system  # noqa: E402

GTA_REGION = {"top": 0.72, "bottom": 0.95, "left": 0.22, "right": 0.78}


class Kimlik:
    """Çeviri yerine kaynağı aynen döndürür."""

    async def translate(self, src, context, wanted=None):
        return src, "kimlik"

    def local_ok(self):
        return False

    def prefetch(self, src, context):
        pass


class SahteClaude:
    """anthropic.AsyncAnthropic yerine: her istek tohumlu lo-hi sn sürer, kaynağı aynen döndürür."""

    def __init__(self, seed, lo, hi):
        self.rng, self.lo, self.hi = random.Random(seed), lo, hi
        self.messages = self
        self.n = 0

    async def create(self, **kw):
        from types import SimpleNamespace as NS
        self.n += 1
        await asyncio.sleep(self.rng.uniform(self.lo, self.hi))
        src = kw["messages"][0]["content"].rsplit("Translate:\n", 1)[1]
        return NS(stop_reason="end_turn", content=[NS(type="text", text=src)])


class SimLoop(asyncio.SelectorEventLoop):
    """Saati elle ilerletilen döngü: çeviri beklemeleri sanal zamanda geçer."""
    now = 0.0

    def time(self):
        return self.now


def advance(loop, t):
    """Saati t'ye götürür; arada dolan zamanlayıcıları kendi anlarında çalıştırır."""
    def drain():
        for _ in range(6):
            loop.run_until_complete(asyncio.sleep(0))
    while True:
        drain()
        due = [h.when() for h in loop._scheduled if not h.cancelled() and h.when() <= t]
        if not due:
            break
        loop.now = max(loop.now, min(due))
    loop.now = max(loop.now, t)
    drain()


def norm(speaker, text):
    t = " ".join(text.split())
    return f"{speaker.upper()}: {t}" if speaker else t


def frames(video, fps):
    cmd = ["ffmpeg", "-loglevel", "error", "-i", str(video), "-vf", f"fps={fps}", "-f", "rawvideo",
           "-pix_fmt", "bgr24", "-s", "1280x720", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = 1280 * 720 * 3
    i = 0
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            break
        yield i / fps, np.frombuffer(buf, np.uint8).reshape(720, 1280, 3)
        i += 1
    p.wait()


def bolge_adlari(truth, n):
    """Okunacak ek bölgeler; eski fixture'da zone_regions yoksa boş (çalışma ve rapor aynı listeyi kullanır)."""
    return list(truth.get("zone_regions", {}))[:n]


def run(video, truth, a):
    textproc.SIMILAR, textproc.PARTIAL_MS, textproc.CLEAR_MS = a.similar, a.partial, a.clear
    ocr.OCR_PARAMS["Det.limit_side_len"] = a.limit
    ocr.OCR_PARAMS["EngineConfig.onnxruntime.intra_op_num_threads"] = a.threads
    tmp = Path(tempfile.mkdtemp())
    main_mod.SPECULATE, main_mod.SPEC_COMPLETE = a.spec > 0, a.spec == 1
    fake = SahteClaude(a.tohum, a.gecikme[0] / 1000, a.gecikme[1] / 1000)
    spec, istek = set(), set()

    class Olcen(Translator):  # hangi metin spekülatif başladı, hangisi yayın için gerçekten istendi
        def _k(self, src):
            return Cache.key(build_system(self.s), self.s["claude_model"], src)

        def prefetch(self, src, context):
            k = self._k(src)
            had = k in self._inflight
            super().prefetch(src, context)
            if not had and k in self._inflight:
                spec.add(k)

        async def translate(self, src, context, wanted=None):
            istek.add(self._k(src))
            return await super().translate(src, context, wanted)

    sahte = a.ceviri == "sahte"
    eng = Engine(tmp, translator_factory=lambda s, c, l: Olcen(s, c, l, client_factory=lambda k: fake) if sahte
                 else Kimlik())
    eng.settings.update({"wait_ms": a.wait, "anthropic_api_key": "sk-ant-sahte-olcum"})
    if sahte:
        eng.translator._sem = asyncio.Semaphore(a.sira)
    eng.settings.put_profile("Ölçüm", {"region": GTA_REGION, "phone_region": truth["phone_region"] if a.phone else None})
    eng.settings.activate("Ölçüm")
    names = bolge_adlari(truth, a.bolge)
    eng.settings.put_profile("Ölçüm", {"areas": [{"name": n, "kind": "bildirim" if n == "bildirim" else "kutu",
                                                  "every_n": a.her, "region": truth["zone_regions"][n]} for n in names]})
    zone_ms = []

    class SureliOcr(Ocr):  # v6: ek bölge başına gerçekten çalışan OCR süresi (durağan karede atlanan sayılmaz)
        def read(self, crop):
            t0 = time.perf_counter()
            out = super().read(crop)
            if self.last_ms and time.perf_counter() - t0 > 0.002:
                zone_ms.append(self.last_ms)
            return out
    eng._zone_ocr = lambda: SureliOcr(engine=eng.ocr.engine)
    eng.zones = eng._zones()
    eng.stab = textproc.Stabilizer(a.wait)
    eng.phone_stab = textproc.PhoneTracker(a.wait)
    pub, cov, keytext, tel, lats = [], [], {}, [], []
    loop = SimLoop()

    async def bc(m):
        if m.get("area") == "phone" and not m.get("zone") and m["type"] in ("cover", "clear", "sub"):
            tel.append({"t": loop.time(), "type": m["type"], "key": m.get("key"), "box": m.get("box"),
                        "line_h": m.get("line_h")})
        if m["type"] == "sub":
            if m.get("lat"):
                lats.append(m["lat"])
            pub.append({"t": loop.time(), "area": "zone" if m.get("zone") else m.get("area", "main"),
                        "text": norm(m["speaker"], m["src"]),
                        "box": m.get("box")})
        elif m["type"] in ("cover", "clear") and m.get("area", "main") == "main":
            cov.append({"t": loop.time(), "type": m["type"], "key": m.get("key"), "box": m.get("box")})
    eng.broadcast = bc
    busy, ocr_ms, processed, total, telc = 0.0, [], 0, 0, []
    it = frames(video, a.fps)
    cur = next(it, None)
    while cur is not None:
        nxt = next(it, None)
        ft, frame = cur
        cur = nxt
        total += 1
        if nxt is not None and nxt[0] <= busy:  # OCR meşgulken daha yeni kare geldi: bu atlanır
            continue
        start = max(ft, busy)
        advance(loop, start)
        t0 = time.perf_counter()
        events = eng.process_frame(frame, ft)
        dt = time.perf_counter() - t0
        ocr_ms.append(dt * 1000)
        if a.kare_ms:  # deterministik: kare atlaması ölçülen OCR süresine (makine yüküne) bağlı olmasın
            dt = a.kare_ms / 1000
        processed += 1
        busy = start + dt
        advance(loop, busy)  # OCR sürerken biten çeviriler kendi anlarında yayınlanır
        # telefon key'leri de 1'den sayar (v5): yalnız ana alan, yoksa ana yamanın metni ezilir
        keytext.update((e[3]["key"], e[1]) for e in events if e[0] == "cover" and e[2] == "main")
        telc.extend((ft, e[0], e[1]) for e in events if e[0] in ("cover", "sub") and e[2] == "phone"
                    and not e[3].get("zone"))
        if events:  # canlıdaki gibi: çeviri beklenirken kareler işlenmeye devam eder
            loop.create_task(eng.handle(events))
    advance(loop, busy + 30)
    bos = len(spec - istek)
    api = {"cagri": fake.n, "spekulatif": len(spec), "bosa_giden": bos, "bosa_oran": bos / fake.n if fake.n else 0.0}
    for c in cov:
        c["text"] = " ".join(keytext.get(c["key"], "").split())
    run.zone_ms, run.total, run.telc, run.lats = zone_ms, total, telc, lats
    return pub, ocr_ms, processed, api, cov, tel


def iou(a, b):
    ix = max(0, min(a["right"], b["right"]) - max(a["left"], b["left"]))
    iy = max(0, min(a["bottom"], b["bottom"]) - max(a["top"], b["top"]))
    inter = ix * iy
    area = lambda r: (r["right"] - r["left"]) * (r["bottom"] - r["top"])  # noqa: E731
    return inter / (area(a) + area(b) - inter)


def score(gt, pub, area):
    items = [g for g in gt[area]]
    subs = [p for p in pub if p["area"] == area]
    first, wrong, dup = {}, [], 0
    for p in subs:
        cands = [(fuzz.ratio(p["text"], norm(g.get("speaker"), g["text"])), k) for k, g in enumerate(items)
                 if g["start"] - 0.2 <= p["t"] <= g["end"] + 1.5]
        best = max(cands, default=(0, None))
        if best[0] < 60:
            wrong.append(p)
        elif best[1] in first:
            dup += 1
        else:
            first[best[1]] = p
    acc, lat, lat_nt, ious, low = [], [], [], [], []
    for k, p in first.items():
        g = items[k]
        ref = norm(g.get("speaker"), g["text"])
        acc.append(1 - min(1, Levenshtein.distance(p["text"], ref) / len(ref)))
        lat.append(p["t"] - g["start"])
        if g.get("box"):
            ious.append(iou(p["box"], g["box"]) if p["box"] else 0.0)
            low.append((round(ious[-1], 2), ref, p["box"], {k: round(v, 4) for k, v in g["box"].items()}))
        if not g.get("typing"):
            lat_nt.append(p["t"] - g["start"])
    missed = [norm(g.get("speaker"), g["text"]) for k, g in enumerate(items) if k not in first]
    return {"n": len(items), "yakalama": len(first) / max(1, len(items)), "dogruluk": float(np.mean(acc)) if acc else 0,
            "yanlis": len(wrong), "cift": dup,
            # eksik yayın: zemin doğrusundan en az 3 karakter kısa (kaçan satır/kelime; tek harf OCR hatası değil)
            "eksik": sum(len(p["text"]) <= len(norm(items[k].get("speaker"), items[k]["text"])) - 3
                         for k, p in first.items()),
            "gecikme_ortanca": float(np.median(lat)) if lat else None,
            "gecikme_p90": float(np.percentile(lat, 90)) if lat else None,
            "gecikme_daktilosuz_ortanca": float(np.median(lat_nt)) if lat_nt else None,
            "kutu_iou_ortalama": float(np.mean(ious)) if ious else None,
            "kutu_iou_min": float(np.min(ious)) if ious else None,
            "kutu_dusuk": sorted(low, key=lambda x: x[0])[:6],
            "kacan": missed, "yanlis_ornek": [p["text"] for p in wrong][:8],
            "hatali": [(p["text"], norm(items[k].get("speaker"), items[k]["text"])) for k, p in first.items()
                       if p["text"] != norm(items[k].get("speaker"), items[k]["text"])][:8]}


def acik(gt, cov):
    """Sözleşme v4 ölçümü: satır başına İngilizcenin yamasız kaldığı süre ve yama altında geçen süre oranı."""
    exp, cvd, dur, none = [], 0.0, 0.0, []
    for g in gt["main"]:
        ref = norm(g.get("speaker"), g["text"])
        d = g["end"] - g["start"]
        dur += d
        # daktiloda ilk cover kısmi metindir: kısa parçada partial_ratio boş eşleşmesin diye en az 3 harf
        m = [c for c in cov if c["type"] == "cover" and g["start"] - 0.2 <= c["t"] <= g["end"]
             and len(c["text"]) >= min(3, len(ref)) and fuzz.partial_ratio(c["text"], ref) >= 85]
        if not m:
            exp.append(d)
            none.append(ref)
            continue
        t0 = max(g["start"], m[0]["t"])
        exp.append(t0 - g["start"])
        # yama ilk eşleşen cover'dan sonra; clear'lar (OCR kaçırma) arada yamayı söndürür, sonraki cover yeniden yakar
        on = t0
        for c in [c for c in cov if t0 < c["t"] < g["end"]] + [{"t": g["end"], "type": "son"}]:
            if c["type"] == "clear" and on is not None:
                cvd += max(0.0, min(g["end"], c["t"] + 0.15) - on)
                on = None
            elif c["type"] == "cover" and on is None:
                on = c["t"]
            elif c["type"] == "son" and on is not None:
                cvd += g["end"] - on
    return {"acik_ortanca": float(np.median(exp)) if exp else None,
            "acik_p90": float(np.percentile(exp, 90)) if exp else None,
            "kapsanan_oran": cvd / dur if dur else None, "cover_yok": len(none), "cover_yok_ornek": none[:6],
            "cover_mesaji": sum(c["type"] == "cover" for c in cov)}


def tabela(gt, pub, cov, kacan):
    """Uzak görev/tabela yazısı altyazıya ya da yamaya karıştı mı. Yanlış öbek = tabelayla aynı anda ekrandaki
    altyazının kaçması (öbek seçimi tabelayı aldı); tabela tek başınayken gelen sub ayrı sorun (sub_sizan)."""
    signs = gt.get("sign") or []
    if not signs:
        return None
    subs = [p for p in pub if p["area"] == "main"]
    sizan = [p["text"] for p in subs if any(fuzz.partial_ratio(s["text"], p["text"]) >= 90 for s in signs)]
    icinde = [c for c in cov if c["type"] == "cover" and any(s["start"] <= c["t"] <= s["end"] for s in signs)]
    kapli = [c for c in icinde if c["box"] and any(iou(c["box"], s["box"]) > 0 for s in signs
                                                   if s["start"] <= c["t"] <= s["end"])]
    ust = [norm(g.get("speaker"), g["text"]) for g in gt["main"]
           if any(s["start"] < g["end"] and g["start"] < s["end"] for s in signs)]
    # sözleşme v5 "yalnız tabela": altyazısız sahnede tabela çevrilmemeli (sub) ve kapatılmamalı (cover)
    yalniz = [s for s in signs if s.get("alone")]
    ic = lambda t: any(s["start"] <= t <= s["end"] for s in yalniz)  # noqa: E731
    return {"tabela": len(signs), "yanlis_sub": len(sizan), "sub_sizan": len(sizan), "sizan_ornek": sizan[:6],
            "yalniz_tabela": len(yalniz), "yalniz_sub": sum(ic(p["t"]) for p in subs),
            "yalniz_cover": sum(c["type"] == "cover" and ic(c["t"]) for c in cov),
            "tabela_sirasinda_cover": len(icinde), "cover_tabelayi_kapsar": len(kapli),
            "tabela_ile_altyazi": len(ust), "tabela_ile_kacan": [x for x in ust if x in kacan]}


def telefon(gt, ev, adim=0.05):
    """Sözleşme v5 telefon balon takibi. TV modeli: key başına son cover/sub kutusunda yama (TV'nin pay'ıyla:
    yatay max(%2, .5 line_h), dikey max(%2, .3 line_h)); key'li clear o yamayı, key'siz clear hepsini siler.
    Zemin doğrusu: uret.py "pos" (kayan sohbette yazının kare kare yeri). adim sn'de bir örneklenir.
    - yanlış konumda yama (yama-sn): hiçbir görünen balon yazısıyla IoU >= 0.3 olmayan yama süresi
      (kayan balonun eski yerinde kalan, kapanan telefonda asılı kalan yama).
    - açıkta kalan İngilizce balon (balon-sn): görünen balon yazısının %80'ini örten yama yokken geçen süre.
    - kayma gecikmesi: balon yeni yerine oturduktan (belirip ya da kayıp durduktan) sonra o yerde örtülene dek
      geçen süre; o yerde hiç örtülmezse orada kaldığı süre sayılır."""
    items = [p for p in gt["phone"] if p.get("pos")]
    if not items:
        return None  # eski (v5 öncesi) zemin doğrusu

    def yer(p, t):
        if not p["start"] <= t < p["end"]:
            return None
        return next((b for t0, b in reversed(p["pos"]) if t0 <= t), None)

    def kapsar(y, b):
        lh, w, h = y["line_h"] or 0, y["box"]["right"] - y["box"]["left"], y["box"]["bottom"] - y["box"]["top"]
        ex, ey = max(w * .02, lh * .5 * 9 / 16), max(h * .02, lh * .3)
        ix = max(0, min(y["box"]["right"] + ex, b["right"]) - max(y["box"]["left"] - ex, b["left"]))
        iy = max(0, min(y["box"]["bottom"] + ey, b["bottom"]) - max(y["box"]["top"] - ey, b["top"]))
        return ix * iy / ((b["right"] - b["left"]) * (b["bottom"] - b["top"]))
    ev, yama, i = sorted(ev, key=lambda e: e["t"]), {}, 0
    yanlis = acik = gorunur = 0.0
    acik_balon, ort = {}, {}
    for t in np.arange(0, gt["duration"], adim):
        while i < len(ev) and ev[i]["t"] <= t:
            e = ev[i]
            i += 1
            if e["type"] == "clear":
                if e["key"] is None:
                    yama.clear()
                else:
                    yama.pop(e["key"], None)
            elif e["key"] is not None and e["box"]:
                yama[e["key"]] = e
        vis = [(p["text"], b) for p in items if (b := yer(p, t))]
        yanlis += adim * sum(not any(iou(y["box"], b) >= 0.3 for _, b in vis) for y in yama.values())
        for text, b in vis:
            gorunur += adim
            ok = any(kapsar(y, b) >= 0.8 for y in yama.values())
            ort.setdefault(text, []).append((t, ok))
            if not ok:
                acik += adim
                acik_balon[text] = acik_balon.get(text, 0) + adim
    gec = []
    for p in items:
        pos = list(p["pos"]) + [(p["end"], None)]
        for (t0, b), (t1, _) in zip(pos, pos[1:]):
            if b is None or t1 - t0 < 0.1:  # kayma animasyonunun ara karesi: yer oturmadı
                continue
            hit = [t for t, ok in ort.get(p["text"], []) if ok and t0 <= t < t1]
            gec.append((hit[0] if hit else t1) - t0)
    return {"kayma_gecikme_ortanca": float(np.median(gec)) if gec else None,
            "kayma_gecikme_p90": float(np.percentile(gec, 90)) if gec else None, "kayma_olay": len(gec),
            "yanlis_konum_yama_sn": round(yanlis, 2), "acik_balon_sn": round(acik, 2),
            "gorunur_balon_sn": round(gorunur, 2), "acik_oran": acik / gorunur if gorunur else None,
            "cover_mesaji": sum(e["type"] == "cover" for e in ev),
            "en_cok_acik": sorted(((round(v, 2), k) for k, v in acik_balon.items()), reverse=True)[:6]}


def birlesik(gt, telc):
    """Telefon: iki ayrı balonu tek balon sanan ("A B") cover/sub olayı sayısı. Olay metni o anda ekrandaki en az iki
    zemin doğrusu mesajını içeriyorsa (partial_ratio >= 90) ve hiçbiriyle tek başına benzer değilse birleşiktir."""
    n, ornek = {"cover": 0, "sub": 0}, []
    for t, kind, text in telc:
        vis = [p["text"] for p in gt["phone"] if p["start"] - 0.2 <= t <= p["end"] + 0.2]
        parca = [v for v in vis if fuzz.partial_ratio(v, text) >= 90 and len(text) >= len(v) + 3]
        if len(parca) >= 2 and not any(fuzz.ratio(v, text) >= 88 for v in vis):
            n[kind] += 1
            ornek.append((round(t, 2), kind, text))
    return {"birlesik_cover": n["cover"], "birlesik_sub": n["sub"], "ornek": ornek[:6]}


def asama(v):
    return (float(np.median(v)), float(np.percentile(v, 90)), len(v)) if v else None


def main():
    ap = argparse.ArgumentParser()
    d = Path(__file__).parent / "cikti"
    ap.add_argument("--video", default=str(d / "gta.mp4"))
    ap.add_argument("--fps", type=float, default=source.FPS)
    ap.add_argument("--wait", type=int, default=800)
    ap.add_argument("--similar", type=int, default=textproc.SIMILAR)
    ap.add_argument("--partial", type=int, default=textproc.PARTIAL_MS)
    ap.add_argument("--clear", type=int, default=textproc.CLEAR_MS)
    ap.add_argument("--limit", type=int, default=ocr.OCR_PARAMS["Det.limit_side_len"])
    ap.add_argument("--threads", type=int, default=ocr.OCR_PARAMS["EngineConfig.onnxruntime.intra_op_num_threads"])
    ap.add_argument("--phone", type=int, default=1)
    ap.add_argument("--ceviri", choices=("sahte", "kimlik"), default="sahte")
    ap.add_argument("--gecikme", type=int, nargs=2, default=(600, 900), help="sahte Claude süresi, ms aralığı")
    ap.add_argument("--tohum", type=int, default=1)
    ap.add_argument("--spec", type=int, default=1,
                    help="spekülatif çeviri: 1 = 2 kare aynı ya da bitmiş cümle, 2 = yalnız 2 kare, 0 = kapalı")
    ap.add_argument("--sira", type=int, default=1, help="Claude'a aynı anda en çok bu kadar istek (ölçüm)")
    ap.add_argument("--bolge", type=int, default=0, help="v6: zemin doğrusundaki ilk N ek bölge okunur (0-3)")
    ap.add_argument("--her", type=int, default=3, help="v6: ek bölge every_n")
    ap.add_argument("--kare-ms", type=int, default=0,
                    help="kare işleme süresi sabit (ms): kare atlaması tekrarlanabilir olur; 0 = ölçülen süre")
    ap.add_argument("--json", help="sonucu bu dosyaya da yaz")
    a = ap.parse_args()
    video = Path(a.video)
    truth = json.loads(video.with_suffix(".json").read_text("utf-8"))
    pub, ms, n, api, cov, tel = run(video, truth, a)
    res = {"parametre": {k: v for k, v in vars(a).items() if k not in ("video", "json")},
           "ocr_ms_ortanca": float(np.median(ms)), "islenen_kare": n, "api": api,
           "main": score(truth, pub, "main"), "phone": score(truth, pub, "phone") if a.phone else None,
           "cover": acik(truth, cov), "tabela": None,
           "telefon_yama": telefon(truth, tel) if a.phone else None,
           "telefon_birlesik": birlesik(truth, run.telc) if a.phone else None,
           "atlanan_kare_orani": 1 - n / max(1, run.total),
           # ana alan aşamaları: ilk görülmeden ms (ortanca, p90); req/resp yalnız API'ye giden satırlar
           "asama": {k: asama([x[k] for x in run.lats if x[k] is not None]) for k in ("stable", "req", "resp", "pub")},
           "bolge_ocr_ms_ortanca": float(np.median(run.zone_ms)) if run.zone_ms else None,
           "bolge_ocr_sayisi": len(run.zone_ms),
           # yalnız okunan bölgelerin öğeleri
           "zone": score({"zone": [z for z in truth.get("zone", []) if z["zone"] in
                                   bolge_adlari(truth, a.bolge)]}, pub, "zone") if a.bolge else None}
    res["tabela"] = tabela(truth, pub, cov, res["main"]["kacan"])
    ek = " (çeviri dahil)" if a.ceviri == "sahte" else ""
    for area in ("main", "phone", "zone"):
        r = res[area]
        if r:
            print(f"{area:5} n={r['n']:3} yakalama {r['yakalama']:.1%} doğruluk {r['dogruluk']:.1%} "
                  f"yanlış {r['yanlis']} çift {r['cift']} eksik {r['eksik']} gecikme{ek} ortanca {r['gecikme_ortanca'] or 0:.2f}s "
                  f"p90 {r['gecikme_p90'] or 0:.2f}s daktilosuz ortanca {r['gecikme_daktilosuz_ortanca'] or 0:.2f}s"
                  + (f" kutu IoU ort {r['kutu_iou_ortalama']:.2f} min {r['kutu_iou_min']:.2f}"
                     if r["kutu_iou_ortalama"] is not None else ""))
    print("aşama (ilk görülmeden ms, ortanca/p90/n): " + ", ".join(
        f"{k} {v[0]:.0f}/{v[1]:.0f}/{v[2]}" for k, v in res["asama"].items() if v))
    c = res["cover"]
    print(f"cover {c['cover_mesaji']} mesaj; İngilizce açıkta kalma ortanca {c['acik_ortanca'] or 0:.2f}s "
          f"p90 {c['acik_p90'] or 0:.2f}s; kapsanan süre oranı {c['kapsanan_oran'] or 0:.1%}; cover'sız satır {c['cover_yok']}")
    if res["tabela"]:
        tb = res["tabela"]
        print(f"tabela {tb['tabela']}: yanlış sub (tabela) {tb['yanlis_sub']}; tek başına tabela {tb['yalniz_tabela']} "
              f"(sırasında sub {tb['yalniz_sub']}, cover {tb['yalniz_cover']}); tabela sırasında cover "
              f"{tb['tabela_sirasinda_cover']} (tabelayı kapsayan {tb['cover_tabelayi_kapsar']}); "
              f"tabelayla aynı anda {tb['tabela_ile_altyazi']} altyazı, yanlış öbek yüzünden kaçan "
              f"{len(tb['tabela_ile_kacan'])} {tb['tabela_ile_kacan']}")
    if res["telefon_yama"]:
        ty = res["telefon_yama"]
        print(f"telefon yama: {ty['cover_mesaji']} cover; yanlış konumda yama {ty['yanlis_konum_yama_sn']:.2f} yama-sn; "
              f"açıkta kalan İngilizce balon {ty['acik_balon_sn']:.2f} / {ty['gorunur_balon_sn']:.2f} balon-sn "
              f"({ty['acik_oran'] or 0:.1%}); kayma gecikmesi ortanca {ty['kayma_gecikme_ortanca'] or 0:.2f}s "
              f"p90 {ty['kayma_gecikme_p90'] or 0:.2f}s ({ty['kayma_olay']} oturma)")
    if res["telefon_birlesik"]:
        tb = res["telefon_birlesik"]
        print(f"telefon birleşik balon: cover {tb['birlesik_cover']}, sub {tb['birlesik_sub']} {tb['ornek']}")
    print(f"OCR ortanca {res['ocr_ms_ortanca']:.0f} ms/kare, {n} kare işlendi, atlanan kare oranı "
          f"{res['atlanan_kare_orani']:.1%}; ek bölge OCR {res['bolge_ocr_sayisi']} kez, ortanca "
          f"{res['bolge_ocr_ms_ortanca'] or 0:.0f} ms")
    if a.ceviri == "sahte":
        print(f"API çağrısı {api['cagri']}, spekülatif {api['spekulatif']}, boşa giden {api['bosa_giden']} "
              f"(gereksiz çağrı oranı {api['bosa_oran']:.1%})")
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
