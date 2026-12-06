"""FastAPI sunucusu (port 8090): boru hattı, HTTP + WebSocket uçları. Sözleşme: ../SOZLESME.md"""
import asyncio
import collections
import copy
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import statistics
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import cv2
from urllib.parse import urlparse

from fastapi import Body, Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

import cost
import notify
import source
import textproc
from ocr import Ocr, crop_region, geometry
from settings import DATA_DIR, Settings
from translate import Cache, LocalEngine, Translator

log = logging.getLogger("altyazi")
SPECULATE = True  # olcum/olc.py --spec 0 ile kapatılır (karşılaştırma)
SPEC_COMPLETE = True  # olcum/olc.py --spec 2 = yalnız 2 kare kuralı
STATIC = Path(__file__).parent / "static"
TR_FAIL = "Çeviri motoru yok ya da hata verdi"
TR_FAIL_ALARM = 5  # art arda bu kadar çevrilemeyen satır: health 503 + ntfy
FRAME_FAIL_MAX = 20  # art arda bu kadar kare işlenemezse oturum hata verip biter
COVER_KEYS = ("box", "line_h", "lines", "cover", "rows")  # sözleşme v4 cover mesajı
AUTH_TTL_S = 30 * 86400  # oturum ömrü (çerez ve sunucu tarafı)
ZONE_KEYS = ("zone", "kind")  # sözleşme v6: ek bölge mesajı (area "phone" + bölge adı ve türü)
TEST_SUB_S = 6  # deneme yazısı bu kadar saniye sonra silinir (canlı akış yokken kimse clear göndermez)
TEST_SUB = {"speaker": "Lucia", "src": "Hey, babe, what you doing? You busy?",
            "tr": "Hey, bebeğim, ne yapıyorsun? Meşgul müsün?"}
# cloudflared (Access arkası) buradan bağlanır; uvicorn --no-proxy-headers ile bu gerçek soket adresidir
TRUSTED_IPS = {"127.0.0.1", "::1"}
AUTH_COOKIE = "altyazi_oturum"
AUTH_FAIL_S = 1.0  # bir IP'nin art arda n. yanlış şifresinde o IP n×bu kadar (en çok 10×) kilitlenir: scrypt çalışmadan 429
AUTH_FAIL_IPS = 256  # sayaç sözlüğünün en çok IP sayısı; dolunca yeni IP eklenmez (eski girdi süresiyle düşer)
AUTH_FAIL_KEEP_S = 600  # IP girdisi son başarısızlıktan bu kadar sonra silinir
AUTH_GLOBAL_WIN_S, AUTH_GLOBAL_MAX, AUTH_GLOBAL_LOCK_S = 600, 30, 30  # pencere içinde bu kadar başarısızlıkta herkese kısa kilit
AUTH_BODY_MAX = 4096  # /api/auth/* gövde üst sınırı (bayt)
# ps5grab register stderr'inden yanıta yalnız bu önekle başlayan (kendi yazdığımız) satırlar geçer
REGISTER_MSGS = ("Kayit basarisiz", "Kayit baslatilamadi", "Kayit dosyasi yazilamadi", "PIN 8 haneli",
                 "Gecersiz --account-id", "Konsol bulunamadi")


def _moved(a: dict, b: dict, kutu: bool = False) -> bool:
    """Yama tazelenmeli mi: kutu kenarı 0.005'ten (~6 px) fazla kaydı, satır sayısı ya da örtme rengi belirgin değişti.
    kutu (sözleşme v9, sabit renk): yalnız bir kenar 0.3 satırdan fazla dışarı taştı (daktilo, yeni satır, kayma);
    küçülme, titreme ve renk yok sayılır (TV kutuyu satır boyunca birleştirir)."""
    if kutu:
        A, B, d = a["box"], b["box"], a["line_h"] * 0.3
        return (max(A["left"] - B["left"], B["right"] - A["right"]) * 16 / 9 > d
                or max(A["top"] - B["top"], B["bottom"] - A["bottom"]) > d)
    rgb = lambda h: [int(h[i:i + 2], 16) for i in (1, 3, 5)]  # noqa: E731
    return (any(abs(a["box"][k] - b["box"][k]) > 0.005 for k in a["box"]) or len(a["rows"]) != len(b["rows"])
            or sum((x - y) ** 2 for x, y in zip(rgb(a["cover"]), rgb(b["cover"]))) > 40 ** 2)


def _name_chars(text: str) -> int:
    """'LUCIA: Hey' -> 'LUCIA:' uzunluğu (isim rengi ölçümü için), konuşmacı yoksa 0."""
    speaker, _ = textproc.split_speaker(text)
    return text.index(":") + 1 if speaker else 0


class Engine:
    """Kaynak -> OCR -> kararlılık (iş parçacığı) -> çeviri -> yayın (asyncio)."""

    def __init__(self, data_dir: Path, translator_factory=None, ocr=None):
        self.data_dir = data_dir
        self.settings = Settings(data_dir)
        self.cache = Cache(data_dir / "cache.db")
        self.local = LocalEngine(data_dir / "models" / "opus-mt-en-tr")
        self.translator = (translator_factory or Translator)(self.settings, self.cache, self.local)
        self.cost = cost.Cost(data_dir / "cost.json")
        self.notifier = notify.Notifier(self.settings, notify.token_file(data_dir))
        self.last_frame_ts = None
        if hasattr(self.translator, "_factory"):  # translate.py'ye dokunmadan: istemci sayaçla sarılır
            self.translator._factory = cost.metered(self.translator._factory, self._on_usage, lambda: self.notifier.notify(
                "auth", "Altyazı: Claude anahtarı reddedildi", "API 401 döndü; panelden anahtarı kontrol et"))
        self._ocr = ocr
        self._phone_ocr = None
        self.clients = set()
        self.tv_socks = set()
        self.last_area = None  # son cover/sub'ın alanı: ek bölge adı, "phone" ya da "main" (/api/state "area")
        self.no_tv_since = time.monotonic()
        self.auto_running = False  # bu oturumu otomatik başlatma açtı
        self.auto_suspended = False  # elle Durdur: PS5 bir kez kapanıp açılana kadar
        self.ps5_ready = False
        self.ps5_misses = 0
        self.status = {"state": "idle", "detail": ""}
        self.source = ""
        self.last_sub = None
        self.last_frame = None
        self.context = collections.deque(maxlen=3)
        self.lats = collections.deque(maxlen=20)  # son ana alan altyazılarının aşama süreleri (/api/state "lat")
        self.seq = 0
        self.phone_seq = 0
        self.stop_ev = threading.Event()
        self.thread = None
        self.loop = None
        self._life = threading.RLock()  # start/stop (API iş parçacıkları + auto_tick) aynı anda çalışmasın
        self._phone_lock = None  # telefon balonları kaynak sırasıyla yayınlansın (loop'ta oluşturulur)
        self._phone_cover = {}  # sözleşme v5: ekrandaki balon key -> son cover mesajı (sub en güncel yerle gider)
        self._phone_floor = 0  # reset_phone öncesi key'ler (eski izleyici) yama çizmez
        self._phone_dead = {}  # çevirisi başarısız balon key -> bölge (None = telefon): yaması silindi, yeniden çizilmesin
        self._phone_sids = {}  # balon metni -> geçmiş id (telefon yeniden açılınca geçmişe tekrar yazılmasın)
        self.translate_fails = 0
        self._detail_before_fail = ""
        self.stab = textproc.Stabilizer(self.settings["wait_ms"])
        self.phone_stab = textproc.PhoneTracker(self.settings["wait_ms"])
        self.key_n = 0  # sözleşme v6: telefon ve ek bölge key'leri tek sayaçtan (TV'de çakışmasın)
        self.zones = self._zones()
        self.zone_seq = 0  # ek bölge sıfırlanınca bekleyen çevirileri geçersiz kılar (telefonunkinden ayrı)
        self._zone_floor = 0  # reset_zones öncesi key'ler yama çizmez
        self._fi = self._zi = 0  # kare sayacı, sıradaki ek bölge
        self.sub_base = textproc.SubtitleBase()  # sözleşme v5: öğrenilmiş altyazı tabanı (oturum başına)
        self.cover_key = 0  # sözleşme v4: her yeni metin (cover) yeni anahtar
        self._covered = False  # ekranda yama var (clear gönderilmeli)
        self.last_cover = None  # (metin, son ana alan cover mesajı): yeni istemciye önce yama, key'i tutan sub
        self._cover_geo = None  # son yayınlanan ana alan geometrisi (aynı key'le tazeleme karşılaştırması)
        self._clear_seq = None  # bu seq'in satırı ekrandan kalktı: geç gelen çevirisi yayınlanır ama last_sub olmaz
        self._last_text = self._spec_text = None  # spekülatif çeviri: önceki kare metni, son erken başlatılan

    @property
    def ocr(self):
        if self._ocr is None:
            self._ocr = Ocr()
        return self._ocr

    @property
    def phone_ocr(self):
        # ayrı örnek: Ocr önceki kareyi önbellekler, iki bölge aynı örnekte birbirini bozar
        if self._phone_ocr is None:
            self._phone_ocr = Ocr(scroll=True)
        return self._phone_ocr

    def _zones(self):
        return [{**a, "st": textproc.PhoneTracker(self.settings["wait_ms"]), "ocr": None, "last": -10 ** 9}
                for a in self.settings["areas"]]

    def _zone_ocr(self):
        return Ocr(engine=self.ocr.engine)

    def _track(self, frame, t, region, ocr, st, extra):
        """Balon izleyicisi (telefon ya da ek bölge) -> handle olayları; key sayacı ortak."""
        ocr.read(crop_region(frame, region))
        st.n = self.key_n
        out = st.feed([b for b in textproc.bubbles(ocr.rows) if not textproc.untranslatable(b[0], main=False)], t)
        self.key_n = st.n
        events = []
        for k, x, key, rows in out:
            if key is None and extra:  # ek bölge boşaldı: key'siz clear telefon balonlarını silerdi
                continue
            geo = geometry(frame, region, rows, _name_chars(x) if k == "sub" else 0) if rows else {}
            if geo is not None:
                events.append((k, x, "phone", {**geo, "key": key, **extra}))
        return events

    def _on_usage(self, model, usage):
        self.cost.add(model, usage)
        self.notifier.check_cost(self.cost.month())

    # --- yayın ---
    async def broadcast(self, msg: dict):
        data = json.dumps(msg, ensure_ascii=False)
        for ws in list(self.clients):
            try:
                await ws.send_text(data)
            except Exception:
                self.clients.discard(ws)

    def set_status(self, state, detail=""):
        self.status = {"state": state, "detail": detail}
        self.notifier.on_status(state, detail, self.source)
        if self.loop:
            asyncio.run_coroutine_threadsafe(self.broadcast({"type": "status", **self.status}), self.loop)

    # --- kare işleme (iş parçacığında) ---
    def process_frame(self, frame, t):
        self.last_frame = frame
        self.last_frame_ts = time.time()
        region = self.settings["region"]
        textproc.set_ignore(self.settings["ignore"])
        crop = crop_region(frame, region)
        lines = self.ocr.read(crop)
        events = []
        # bölgedeki uzak görev/tabela yazısı altyazı sayılmaz (sözleşme v4); satır kutusu olmayan OCR'da düz metin
        raw = textproc.subtitle_rows(getattr(self.ocr, "rows", []))
        # sözleşme v5: tabana inmeyen öbek (altyazısız ekrandaki tabela) metin sayılmaz
        oy = int(region["top"] * frame.shape[0])
        rows = self.sub_base.pick(raw, oy, crop.shape[0])
        text = "\n".join(textproc.clean_line(r[2], r[3]) for r in rows) if raw else textproc.clean_text(lines)
        if textproc.untranslatable(text):  # tabela/menü/kırpık parça: yama da çizilmez (boş kare gibi)
            text = ""
        self.stab.cover = self.settings["style"].get("placement") == "cover"
        kutu = self.stab.confirm = self.stab.cover and self.settings["style"].get("patch", "kutu") != "oyun"
        feed = self.stab.feed(text, t)
        # spekülatif çeviri: aday metin 2 kare aynıysa (bitmiş cümlede ilk karede) kararlılık beklenirken başla
        # cover modunda ilk karede feed'de ("cover", ..) olur: spekülasyonu yalnız sub engeller (yoksa 1 kare geç başlıyordu)
        spec = (SPECULATE and all(k != "sub" for k, _ in feed) and self.stab.cand and text != self._spec_text
                and (text == self._last_text or (SPEC_COMPLETE and textproc.looks_complete(text))))
        if spec:
            self._spec_text = text
        self._last_text = text
        for k, x in feed:
            geo = None
            if k == "cover":  # yeni metin ilk karede: kararlılık beklenmeden yama (sözleşme v4)
                self.cover_key += 1
                geo = geometry(frame, region, rows)
                if geo is None:
                    continue
                geo["key"] = self.cover_key
            elif k == "sub":  # kararlı metin yayınlanırken o anki kutusu (sözleşme v3)
                geo = geometry(frame, region, rows, _name_chars(x))
                self.sub_base.learn(rows, oy)
                if geo is not None and self.stab.cover:
                    geo["key"] = self.cover_key
            # gecikme ölçümü: kararlı metnin ilk görüldüğü ve kabul edildiği kare zamanı (loop saatiyle aynı taban)
            events.append((k, x, "main", geo, (self.stab.since, t)) if k == "sub" else (k, x, "main", geo))
            if geo is not None:
                self._cover_geo = geo
        if spec:  # yamadan (cover) sonra: yama beklemesin
            events.append(("spec", text, "main", None))
        if not feed and self.stab.cover and self.stab.covered and rows and self._cover_geo and self.stab._same(text, self.stab.covered):  # yalnız kararlılığın kabul ettiği metin
            # aynı metin sürerken yama tazelenir (aynı key): daktiloyla büyüyen kutu, hareketli sahnede değişen zemin
            geo = geometry(frame, region, rows)
            if geo is not None and _moved(self._cover_geo, geo, kutu):
                geo["key"] = self.cover_key
                self._cover_geo = geo
                events.append(("cover", text, "main", geo))
        phone = self.settings["phone_region"]
        if phone:
            events += self._track(frame, t, phone, self.phone_ocr, self.phone_stab, {})
        zones = self.zones
        self._fi += 1
        for i in range(len(zones)):  # karede en çok bir ek bölge: sırası gelmiş (every_n dolmuş) ilk bölge
            z = zones[(self._zi + i) % len(zones)]
            if self._fi - z["last"] >= z["every_n"]:
                z["last"], self._zi = self._fi, (self._zi + i + 1) % len(zones)
                z["ocr"] = z["ocr"] or self._zone_ocr()
                events += self._track(frame, t, z["region"], z["ocr"], z["st"], {"zone": z["name"], "kind": z["kind"]})
                break
        # handle() sub'da çeviriyi bekler: aynı karenin yama/clear olayları (telefon balonu kayması) onu beklemesin
        return sorted(events, key=lambda e: e[0] == "sub")

    async def _clear(self, area="main"):
        if area == "phone":  # yalnız telefon balonları; ek bölgelerinkiler kendi key'li clear'larıyla gider
            self._phone_cover = {k: m for k, m in self._phone_cover.items() if m.get("zone")}
            self._phone_dead = {k: z for k, z in self._phone_dead.items() if z}
            await self.broadcast({"type": "clear", "area": "phone"})
        elif self.last_sub is not None or self._covered:
            self.last_sub, self._covered, self.last_cover = None, False, None
            await self.broadcast({"type": "clear", "area": "main"})

    async def handle(self, events, stop_ev=None):
        for kind, text, *rest in events:
            area = rest[0] if rest else "main"
            geo = (rest[1] if len(rest) > 1 else None) or {}
            if kind in ("cover", "sub"):
                self.last_area = geo.get("zone") or area
            if stop_ev is not None and stop_ev.is_set():  # durdurulmuş oturumun olayı
                return
            if kind == "spec":  # yayın sırasını (seq) değiştirmez; sonucu önbellekte/süren görevde bekler
                if self.settings["style"].get("placement") != "cover" and self.last_sub is not None:
                    await self._clear()  # fixed: yeni satır görününce eski Türkçe hemen kalkar (bayat çeviri yanıltır)
                self.translator.prefetch(textproc.split_speaker(text)[1], list(self.context))
                continue
            if kind == "cover":  # yama hemen; çeviri ve seq'e dokunmaz
                floor = self._zone_floor if geo.get("zone") else self._phone_floor
                if area == "phone" and (geo.get("key") in self._phone_dead or 0 < (geo.get("key") or 0) <= floor):
                    continue  # çevrilemeyen balon ya da alan sıfırlanmadan önceki (yoldaki karenin) balonu
                self._covered = True
                msg = {"type": "cover", "area": area, "key": geo.get("key"),
                       **{k: geo[k] for k in COVER_KEYS + ZONE_KEYS if k in geo}}
                if area == "main":
                    self.last_cover = (text, msg)
                else:
                    self._phone_cover[msg["key"]] = msg
                await self.broadcast(msg)
                continue
            if area == "phone" and kind == "clear" and geo.get("key") is not None:  # tek balon gitti (v5)
                self._phone_cover.pop(geo["key"], None)
                self._phone_dead.pop(geo["key"], None)
                await self.broadcast({"type": "clear", "area": "phone", "key": geo["key"]})
                continue
            if area == "phone":
                # telefon balonları birbirini silmez: yalnız temizleme/oturum sonu bekleyen çeviriyi geçersiz kılar
                self.phone_seq += kind == "clear"
            elif kind == "sub":  # yeni satır bekleyen eskisini geçersiz kılar; clear kılmaz (sözleşme v4)
                self.seq += 1
            if kind == "clear":
                if area != "phone":
                    self._clear_seq = self.seq
                await self._clear(area)
                continue
            if area == "phone":
                # önbellekten hemen dönen yeni balon, ağdan çeviri bekleyen eskisinden önce yayınlanmasın:
                # TV örtüşen eski yamayı siler, sıra ters olursa yeni balon kaybolur
                self._phone_lock = self._phone_lock or asyncio.Lock()
                async with self._phone_lock:
                    floor = self._zone_floor if geo.get("zone") else self._phone_floor
                    if 0 < (geo.get("key") or 0) <= floor:
                        continue  # kilitte beklerken bölge sıfırlandı: eski key'in sub'ı eski yerinde çıkmasın
                    await self._phone_sub(text, geo)
                continue
            seq = self.seq
            speaker, body = textproc.split_speaker(text)
            if speaker and self.settings.auto_name_color(speaker):  # yeni konuşmacı: renk TV'ye altyazıdan önce gitsin
                await self.broadcast({"type": "style", **self.settings["style"]})
            frames = rest[2] if len(rest) > 2 else None
            shown = None  # sözleşme v11: hibritte önce yayınlanan yerel sub

            async def early(loc, seq=seq, speaker=speaker, body=body, text=text, geo=geo, frames=frames):
                nonlocal shown
                if seq == self.seq and not (stop_ev is not None and stop_ev.is_set()):
                    shown = await self._main_pub(seq, text, speaker, body, loc, "local", geo, frames, None)

            tr, engine = await self.translator.translate(body, list(self.context), lambda: seq == self.seq, **self._early(early))
            sent = getattr(self.translator, "timing", lambda _: None)(body)
            if shown and tr and tr != shown["tr"]:  # geçmişte Claude çevirisi kalsın (bayat olsa da)
                self.cache.set_history_tr(shown["id"], tr)
            # bu arada yeni satır geldi ya da oturum bitti: eski altyazıyı gösterme. Yalnız ekrandan kalkmışsa
            # yayınlanır (TV asgari süreyi uygular, sözleşme v4) ama last_sub olmaz (yeni istemciye tekrar gitmesin)
            if seq != self.seq or (stop_ev is not None and stop_ev.is_set()):
                continue
            late = self._clear_seq == seq
            if tr is None:
                # yeni satır çevrilemedi: önceki altyazı ekranda yanlış kalmasın (zaten kalktıysa ya da daha yeni
                # metnin yaması çizildiyse o yamayı silme; TV yeni key'de eskiyi zaten kaldırır)
                # hibritte Claude NOISE/şüpheli/ret dedi: ekrandaki yerel metin de bu yolla kalkar
                if not late and geo.get("key", self.cover_key) == self.cover_key:
                    await self._clear()
                if engine == "none":
                    self._translate_failed()
                continue
            self._translate_ok()
            if shown and tr == shown["tr"]:
                continue  # Claude yerelle aynı: ikinci sub yok
            await self._main_pub(seq, text, speaker, body, tr, engine, geo, frames, sent, shown)

    def _early(self, f):
        """translate() hibrit argümanı (v11); hibrit kapalıysa ya da çevirmen bilmiyorsa (test sahteleri) yok."""
        return {"early": f} if getattr(self.translator, "hybrid_ok", lambda: False)() else {}

    async def _main_pub(self, seq, text, speaker, body, tr, engine, geo, frames, sent, shown=None):
        """Ana alan sub'ını yayınlar -> mesaj | None (yayınlanmadı). shown: aynı satırın önce yayınlanan yerel sub'ı
        (v11): aynı id/key ile yerine geçer, geçmişe yeni satır eklenmez."""
        late = self._clear_seq == seq
        if late and not (self.settings["style"].get("placement") == "cover" and geo.get("box")):
            return None  # yamasız (fixed) yolda TV'nin asgari süre zamanlayıcısı yok: ekranda takılı kalırdı
        if geo.get("key", self.cover_key) != self.cover_key:
            # çeviri beklerken yeni metnin yaması çizildi: aynı metnin yeni yamasıysa ona bağlan, değilse bayat
            lc = self.last_cover
            if not (lc and (textproc.similar(text, lc[0]) or lc[0].startswith(text))):
                return None
            geo = {**geo, **{k: lc[1][k] for k in COVER_KEYS + ("key",) if k in lc[1]}}
        if shown is None:
            self.context.append(body)
            now = time.time()
            sid = self.cache.add_history(now, speaker, body, tr, engine)
        else:
            sid, now = shown["id"], shown["ts"]
        msg = {"type": "sub", "area": "main", "id": sid, "speaker": speaker, "src": body, "tr": tr, "ts": now,
               "engine": engine, **geo}
        if frames is not None:
            msg["lat"] = self._lat(frames, sent, keep=shown is None)
        if not late:
            self.last_sub = msg
        await self.broadcast(msg)
        return msg

    def _lat(self, frames, sent, keep=True):
        """Sözleşme ek (2026-12-06): ilk görülme anından ms: kararlı kabul, Claude isteği/cevabı (önbellekte None), yayın.
        keep=False: hibritte Claude'un ikinci sub'ı; yalnız loglanır, ortancalar ilk görünen sub'ı ölçer (v11)."""
        first, stable = frames
        ms = lambda t: None if t is None else round((t - first) * 1000)  # noqa: E731
        lat = {"stable": ms(stable), "req": ms(sent and sent[0]), "resp": ms(sent and sent[1]),
               "pub": ms(asyncio.get_running_loop().time())}
        if keep:
            self.lats.append(lat)
        log.info("gecikme %s%s", "" if keep else "claude ", lat)
        return lat

    async def _phone_sub(self, text, geo):
        zone = geo.get("zone")
        cur = (lambda: self.zone_seq) if zone else (lambda: self.phone_seq)
        seq = cur()
        speaker, body = textproc.split_speaker(text)
        if speaker and self.settings.auto_name_color(speaker):  # telefonda da aynı süzgeç (split_speaker) ve palet
            await self.broadcast({"type": "style", **self.settings["style"]})
        # bildirim diyalogla ilgisiz: önceki satırlar bağlam olarak gitmez
        ctx = [] if geo.get("kind") == "bildirim" else list(self.context)
        shown = None  # sözleşme v11: hibritte önce yayınlanan yerel çeviri

        async def pub(tr, engine, again=False):
            sid = self._phone_sids.get(body)
            if sid is None:
                sid = self._phone_sids[body] = self.cache.add_history(time.time(), speaker, body, tr, engine, "phone")
                if len(self._phone_sids) > 200:
                    self._phone_sids.pop(next(iter(self._phone_sids)))
            g, key = geo, geo.get("key")
            if key is not None and key in self._phone_cover:  # çeviri beklerken balon kaydıysa en son yeriyle
                g = {**geo, **{k: v for k, v in self._phone_cover[key].items() if k in COVER_KEYS}}
            elif key is not None and (again or geo.get("kind") != "bildirim"):
                # balon kayboldu; kısa bildirimin çevirisi ise son yerinde yayınlanır (TV okuma süresince tutar).
                # Claude'un ikinci sub'ı gitmiş balona gitmez: TV onu yeni bir not olarak ikinci kez gösterirdi
                return False
            await self.broadcast({"type": "sub", "area": "phone", "id": sid, "speaker": speaker,
                                  "src": body, "tr": tr, "ts": time.time(), "engine": engine, **g})
            return True

        async def early(loc):
            nonlocal shown
            if seq == cur() and await pub(loc, "local"):
                shown = loc

        tr, engine = await self.translator.translate(body, ctx, lambda: seq == cur(), **self._early(early))
        if shown and tr and tr != shown and self._phone_sids.get(body) is not None:  # geçmişte Claude çevirisi
            self.cache.set_history_tr(self._phone_sids[body], tr)
        if tr and seq == cur():  # telefon satırı çevrilemezse ana altyazıya dokunma
            if tr != shown:  # Claude yerelle aynıysa ikinci sub yok
                await pub(tr, engine, again=shown is not None)
        elif not tr and seq == cur() and (geo.get("key") in self._phone_cover or (shown and geo.get("key") is not None)):
            # çevrilemedi (hibritte Claude NOISE/şüpheli dedi): orijinal mesajın üstünde boş yama ya da yerel metin kalmasın
            key = geo["key"]
            self._phone_cover.pop(key, None)
            self._phone_dead[key] = zone
            await self.broadcast({"type": "clear", "area": "phone", "key": key})

    async def reset_phone(self):
        """Telefon alanı değişti/kapandı: izleyici sıfır, bekleyen çeviriler geçersiz, TV'deki yamalar silinir."""
        n = self.phone_stab.n
        self.phone_stab = textproc.PhoneTracker(self.settings["wait_ms"])
        self.phone_stab.n = self._phone_floor = n  # yoldaki karenin eski key'leri yenileriyle çakışmasın
        self.phone_seq += 1
        await self._clear("phone")

    async def reset_zones(self):
        """Ek bölgeler değişti: izleyiciler yeniden, bekleyen çevirileri geçersiz, TV'deki yamaları silinir."""
        self.zones = self._zones()
        self._zone_floor = self.key_n
        self.zone_seq += 1
        for k in [k for k, m in self._phone_cover.items() if m.get("zone")]:
            del self._phone_cover[k]
            await self.broadcast({"type": "clear", "area": "phone", "key": k})

    def _translate_failed(self):
        self.translate_fails += 1
        if self.status["detail"] != TR_FAIL:
            self._detail_before_fail = self.status["detail"]
            self.set_status(self.status["state"], TR_FAIL)
        if self.translate_fails >= TR_FAIL_ALARM:
            self.notifier.notify("translate", "Altyazı: çeviri çalışmıyor",
                                 f"Art arda {self.translate_fails} satır çevrilemedi (kredi, kota, model ya da ağ)")

    def _translate_ok(self):
        self.translate_fails = 0
        if self.status["detail"] == TR_FAIL:
            self.set_status(self.status["state"], self._detail_before_fail)

    def _end_session(self):
        """Durdurma/kaynak sonu: bekleyen çeviriler geçersiz, ekran temiz, bağlam sıfır."""
        def end():  # seq'ler handle ile aynı (loop) iş parçacığında değişsin
            self.seq += 1
            self.phone_seq += 1
            self.zone_seq += 1
            self.context.clear()
            self._phone_cover.clear()  # yeni oturumun izleyicisi key'leri 1'den sayar
        if self.loop:
            self.loop.call_soon_threadsafe(end)
            asyncio.run_coroutine_threadsafe(self._clear(), self.loop)
        else:
            end()
            self.last_sub = self.last_cover = None

    @staticmethod
    def _log_failure(fut):
        if not fut.cancelled() and fut.exception() is not None:
            log.error("olay işleme", exc_info=fut.exception())

    def _run(self, spec, stop_ev):
        def status(state, detail=""):
            if not stop_ev.is_set():
                self.set_status(state, detail)
        try:
            frames = source.open_source(spec, self.settings, self.data_dir, stop_ev, status,
                                        allow_wake=not self.auto_running)
            if spec != "ps5":
                status("streaming", spec)
            fails = 0
            for frame, t in frames:
                try:
                    events = self.process_frame(frame, t)
                except Exception:  # tek bozuk kare oturumu öldürmesin; sürekli hata error yoluna düşer
                    fails += 1
                    log.exception("kare işleme")
                    if fails >= FRAME_FAIL_MAX:
                        raise
                    continue
                fails = 0
                self.notifier.ok()
                if events and not stop_ev.is_set():
                    asyncio.run_coroutine_threadsafe(self.handle(events, stop_ev), self.loop).add_done_callback(
                        self._log_failure)
            if spec != "ps5":  # ps5 üreteci kendi bitiş nedenini (PS5 kapandı) yazdı
                status("idle", "Kaynak bitti")
        except Exception as e:
            log.exception("boru hattı")
            status("error", str(e))
        finally:
            if not stop_ev.is_set():
                self._end_session()

    def start(self, spec, auto=False):
        with self._life:
            if not self.stop(end=False):
                raise RuntimeError("Önceki kaynak hâlâ kapanıyor, birkaç saniye sonra tekrar dene")
            self.auto_running = auto
            self.stop_ev = threading.Event()
            self.stab = textproc.Stabilizer(self.settings["wait_ms"])
            self.phone_stab = textproc.PhoneTracker(self.settings["wait_ms"])
            self._phone_floor = self._zone_floor = self.key_n = 0
            self.zones = self._zones()
            self.sub_base = textproc.SubtitleBase()
            self.source = spec
            if self.loop:  # ilk çevirinin bağlantı kurma süresini oturum başına al
                asyncio.run_coroutine_threadsafe(self.translator.warm(), self.loop)
            self.set_status("connecting", spec)
            self.thread = threading.Thread(target=self._run, args=(spec, self.stop_ev), daemon=True)
            self.thread.start()

    def stop(self, manual=False, detail="Durduruldu", end=True) -> bool:
        """-> True: çalışan iş parçacığı kalmadı. Bekleme süreleri stop olayıyla kesilir.
        end=False: start() içinden yeniden başlatma; süren hata sayacı sıfırlanmaz."""
        with self._life:
            if manual and self.running():  # boşta basılan Durdur otomatiği askıya almasın
                self.auto_suspended = True
            if end:  # oturum bitti: süren hata/çeviri arızası sayaçları kapanır
                self.notifier.ok()
                self.translate_fails = 0
            self.auto_running = False
            self.stop_ev.set()
            if self.thread:
                self.thread.join(timeout=30)
                if self.thread.is_alive():
                    return False
                self.thread = None
                self._end_session()
                self.set_status("idle", detail)
            return True

    def running(self) -> bool:
        t = self.thread  # stop() başka iş parçacığında None yapabilir
        return t is not None and t.is_alive()

    def auto_wait(self):
        if not self.settings["auto_start"] or self.auto_suspended or self.running():
            return None
        return "tv" if not self.tv_socks else "ps5"

    async def auto_tick(self):
        """~10 sn'de bir: PS5 hazır + TV bağlı -> başlat; PS5 kapandı ya da 60 sn TV yok -> (otomatik oturumu) durdur."""
        self.notifier.tick()
        now = time.monotonic()
        if self.tv_socks:
            self.no_tv_since = None
        elif self.no_tv_since is None:
            self.no_tv_since = now
        if not self.tv_socks:  # PS5 yalnız TV bağlıyken yoklanır
            if now - self.no_tv_since >= 60:
                # TV kapandı = oturum bitti: elle Durdur askısı da biter (PS5 TV'siz yoklanmadığından
                # ertesi gün kapanıp açıldığı görülmez, askı sonsuza dek kalırdı)
                self.auto_suspended = False
                if self.auto_running and self.running():
                    await asyncio.to_thread(self.stop, False, "Otomatik durdu: TV bağlı değil")
            return
        host = self.settings["ps5"]["host"]
        if not host:
            return
        found = await asyncio.to_thread(source.discover, host)
        if not found and not self.running():  # akış dururken IP değişmiş olabilir (2 dk'da bir, mac kontrollü)
            new = await asyncio.to_thread(source._relocate, self.settings, self.data_dir / "regist.json",
                                          lambda s, d: log.info("%s", d))
            if new:
                found = await asyncio.to_thread(source.discover, new)
        state = found[0].get("state") if found else None
        self.ps5_ready = state == "ready"
        self.ps5_misses = 0 if found else self.ps5_misses + 1
        # tek UDP kaybı "kapalı" sayılmasın; kareler akıyorsa keşif kaçırması da (yük altındaki Wi-Fi)
        fresh = self.running() and self.last_frame_ts and time.time() - self.last_frame_ts < 5
        if state == "standby" or (self.ps5_misses >= 2 and not fresh):
            self.auto_suspended = False  # PS5 kapandı: elle durdurma askısı biter
            if self.auto_running and self.running():
                await asyncio.to_thread(self.stop, False, "Otomatik durdu: PS5 kapalı")
        elif self.ps5_ready and self.auto_wait() == "ps5" and (self.data_dir / "regist.json").exists():
            await asyncio.to_thread(self.start, "ps5", True)

    def state(self):
        return {**self.status, "source": self.source, "last_sub": self.last_sub,
                "engine_ready": bool(self.settings.api_key) or self.translator.local_ok(),
                "engines": {"claude": bool(self.settings.api_key), "local": self.translator.local_ok()},
                "ocr_ms": round(self._ocr.last_ms, 1) if isinstance(self._ocr, Ocr) else None,
                "auto": bool(self.settings["auto_start"]) and not self.auto_suspended,
                "profile": self.settings["active_profile"], "game": self.settings["game_name"],
                "engine": self.settings["engine"], "area": self.last_area, "running": self.running(),
                "auto_wait": self.auto_wait(), "ps5_ready": self.ps5_ready, "tv_clients": len(self.tv_socks),
                "cost_today_usd": round(self.cost.today(), 4), "cost_month_usd": round(self.cost.month(), 4),
                "lat": {k: (statistics.median(v) if (v := [x[k] for x in self.lats if x[k] is not None]) else None)
                        for k in ("stable", "req", "resp", "pub")}, "lat_n": len(self.lats)}

    def health(self):
        err_s = self.notifier.error_for()
        age = None if self.last_frame_ts is None else round(time.time() - self.last_frame_ts, 1)
        stalled = self.status["state"] == "streaming" and age is not None and age > 15  # akıyor görünüp kare yok
        return {"ok": err_s < notify.LONG_ERROR_S and not stalled and self.translate_fails < TR_FAIL_ALARM,
                "state": self.status["state"], "error_for_s": round(err_s),
                "errors": self.notifier.errors, "ocr_loaded": self._ocr is not None, "last_frame_age_s": age,
                "translate_fail_streak": self.translate_fails,
                "translator_ready": bool(self.settings.api_key) or self.translator.local_ok()}


AUTO_POLL_S = 10
DEFAULT_HOSTS = ["localhost", "127.0.0.1", "192.168.1.56", "altyazi.example.com"]


def allowed_hosts() -> list:
    """DNS rebinding'e karşı kabul edilen Host adları (port hariç). ALTYAZI_HOSTS=a,b ile genişler."""
    extra = [h.strip() for h in os.environ.get("ALTYAZI_HOSTS", "").split(",") if h.strip()]
    return DEFAULT_HOSTS + extra


def _same_origin(request: Request):
    """Basit CSRF önlemi: Origin varsa Host ile aynı olmalı; yoksa tarayıcı cross-site demiş olmamalı."""
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Başka siteden istek reddedildi")
    if not origin and request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Başka siteden istek reddedildi")


class PanelAuth:
    """Ev ağından yazma uçları için panel şifresi: scrypt özeti data/panel_auth.json'da, oturum jetonları bellekte."""

    def __init__(self, path: Path):
        self.path, self.tokens, self.lock = path, {}, asyncio.Lock()  # tokens: jeton -> bitiş
        self.fails = {}  # IP -> (art arda yanlış, kilit bitişi, son deneme)
        self.recent, self.glob_until = collections.deque(), 0.0  # tüm IP'lerin son başarısızlık zamanları, genel kilit bitişi

    def is_set(self) -> bool:
        return self.path.exists()

    @staticmethod
    def _hash(pw: str, salt: bytes) -> bytes:
        return hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1)

    def set_password(self, pw: str):
        salt = os.urandom(16)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"salt": salt.hex(), "hash": self._hash(pw, salt).hex()}, f)
        self.tokens.clear()  # şifre değişince eski oturumlar düşer

    def check(self, pw: str) -> bool:
        d = json.loads(self.path.read_text())
        return hmac.compare_digest(self._hash(pw, bytes.fromhex(d["salt"])), bytes.fromhex(d["hash"]))

    def ok(self, request: Request) -> bool:
        return bool(request.client and request.client.host in TRUSTED_IPS) or self.session(request)

    def session(self, request) -> bool:
        """Yalnız geçerli oturum çerezi (loopback güveni yok)."""
        exp = self.tokens.get(request.cookies.get(AUTH_COOKIE))
        if exp is not None and exp < time.time():
            self.tokens.pop(request.cookies.get(AUTH_COOKIE), None)
            return False
        return exp is not None

    def login(self, resp: Response) -> dict:
        now = time.time()
        for t in [t for t, e in self.tokens.items() if e < now]:  # süresi dolanlar birikmesin
            del self.tokens[t]
        token = secrets.token_urlsafe(32)
        self.tokens[token] = time.time() + AUTH_TTL_S
        resp.set_cookie(AUTH_COOKIE, token, max_age=AUTH_TTL_S, httponly=True, samesite="strict")
        return {"ok": True, "set": True}


async def _auth_body(request: Request) -> dict:
    """Auth uçlarında gövdeyi ayrıştırmadan önce boyut sınırı (Content-Length yalansa/yoksa akışta da kesilir)."""
    cl = request.headers.get("content-length", "")
    if cl.isdigit() and int(cl) > AUTH_BODY_MAX:
        raise HTTPException(413, "Gövde çok büyük")
    buf = b""
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > AUTH_BODY_MAX:
            raise HTTPException(413, "Gövde çok büyük")
    try:
        body = json.loads(buf)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(400, "Geçersiz gövde")
    return body


def _password(body: dict) -> str:
    pw = body.get("password")
    if not isinstance(pw, str) or not 6 <= len(pw) <= 200:  # üst sınır: scrypt'e dev girdi gitmesin
        raise HTTPException(400, "Şifre 6-200 karakter olmalı")
    return pw


def ws_origin_ok(origin: str | None, hosts: list, tv: bool = False) -> bool:
    if origin is None:  # tarayıcı WS'de Origin'i hep gönderir; yoksa tarayıcı dışı istemci (Origin'i zaten taklit edebilir)
        return True
    # Tizen paketli uygulama file:// ya da null ile bağlanır; kötü site sandbox iframe ile de "null" gönderir:
    # yalnız tv_host IP'si ya da geçerli oturum çerezi (loopback güveni yok: sunucudaki tarayıcıda kötü sayfa)
    if origin == "null" or origin.startswith("file://"):
        return tv
    return urlparse(origin).hostname in hosts


def create_app(engine: Engine | None = None) -> FastAPI:
    eng = engine or Engine(DATA_DIR)

    @asynccontextmanager
    async def lifespan(app):
        eng.loop = asyncio.get_running_loop()

        async def auto_loop():
            while True:
                await asyncio.sleep(AUTO_POLL_S)
                try:
                    await eng.auto_tick()
                except Exception:
                    log.exception("otomatik başlatma")
        task = asyncio.create_task(auto_loop())
        yield
        task.cancel()
        eng.stop()

    app = FastAPI(title="altyazi", lifespan=lifespan)
    app.state.engine = eng
    hosts = allowed_hosts()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    auth = app.state.auth = PanelAuth(eng.data_dir / "panel_auth.json")

    def _tv(request) -> bool:
        return bool(request.client and eng.settings["tv_host"] and request.client.host == eng.settings["tv_host"])

    def _tv_cors(request: Request, resp: Response):
        if _tv(request):  # TV uygulaması farklı origin'den okur; başka siteler yanıtı okuyamasın
            resp.headers["Access-Control-Allow-Origin"] = "*"

    def _guard(request: Request):
        # sözleşme v10: TV kumandasi yalniz Baslat/Durdur icin ayardaki tv_host IP'sinden sifresiz (gercek soket adresi)
        if request.url.path in ("/api/start", "/api/stop") and request.client and request.client.host == eng.settings["tv_host"]:
            if not auth.ok(request):
                request.state.tv_istisna = True  # start: şifresiz istisna yalnız ps5 başlatır; girişli istek kısıtsız
                return
        _same_origin(request)
        if not auth.ok(request):
            raise HTTPException(401, "Panel şifresi gerekli")
    # yazma ve yan etkili uçlar; TV yalnız GET /api/settings, /api/frame.jpg ve /ws (yalnız hello) kullanır
    guard = Depends(_guard)
    same_origin = Depends(_same_origin)
    app.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")

    @app.get("/")
    def index():
        f = STATIC / "index.html"
        if f.exists():  # js/css'e sürüm ekle: Cloudflare/tarayıcı eski panel.js'i yeni sayfayla birleştirmesin
            html = f.read_text()
            for a in ("js/panel.js", "css/panel.css"):
                html = html.replace(f'"{a}"', f'"{a}?v={int((STATIC / a).stat().st_mtime)}"') if (STATIC / a).exists() else html
            return HTMLResponse(html, headers={"Cache-Control": "no-cache"})
        return HTMLResponse("<!doctype html><meta charset=utf-8><p>Panel yükleniyor...</p>")

    @app.get("/api/auth")
    def auth_state(request: Request):
        return {"ok": auth.ok(request), "set": auth.is_set()}

    @app.post("/api/auth/login", dependencies=[same_origin])
    async def auth_login(request: Request, resp: Response):
        pw = _password(await _auth_body(request))
        ip = request.client.host if request.client else ""
        async with auth.lock:  # denemeler sıraya girer; kilit denetimi scrypt'ten önce, bu yüzden paralel istek ek deneme kazanmaz
            now = time.time()
            n, until, _ = auth.fails.get(ip, (0, 0.0, 0.0))
            wait = max(until, auth.glob_until) - now
            if wait > 0:
                raise HTTPException(429, "Çok fazla yanlış deneme; biraz bekle", headers={"Retry-After": str(int(wait) + 1)})
            if auth.is_set() and await asyncio.to_thread(auth.check, pw):
                auth.fails.pop(ip, None)
                return auth.login(resp)
            for k in [k for k, v in auth.fails.items() if v[2] + AUTH_FAIL_KEEP_S < now]:
                del auth.fails[k]  # süresi dolan girdiler (ekleme sırasına bakılmaz)
            if ip in auth.fails or len(auth.fails) < AUTH_FAIL_IPS:
                auth.fails[ip] = (n + 1, now + min(n + 1, 10) * AUTH_FAIL_S, now)
            auth.recent.append(now)  # IP değiştirerek sayaç sıfırlatmaya karşı genel pencere
            while auth.recent and auth.recent[0] < now - AUTH_GLOBAL_WIN_S:
                auth.recent.popleft()
            if len(auth.recent) >= AUTH_GLOBAL_MAX:
                auth.glob_until, _ = now + AUTH_GLOBAL_LOCK_S, auth.recent.clear()
        raise HTTPException(401, "Şifre yanlış")

    @app.post("/api/auth/password", dependencies=[same_origin])
    async def auth_password(request: Request, resp: Response):
        """İlk kurulum (şifre yokken) ya da girişli/yerel istemciden değiştirme."""
        pw = _password(await _auth_body(request))
        async with auth.lock:  # kontrol + yazma + jeton tek adımda: eşzamanlı kurulum/giriş yarışmasın
            if auth.is_set() and not auth.ok(request):
                raise HTTPException(401, "Panel şifresi gerekli")
            await asyncio.to_thread(auth.set_password, pw)
            return auth.login(resp)

    @app.get("/api/state")
    def get_state(request: Request, resp: Response):
        _tv_cors(request, resp)
        return eng.state()

    @app.get("/api/health")
    def health(resp: Response):
        h = eng.health()
        if not h["ok"]:
            resp.status_code = 503  # Kuma HTTP izleyicisi 5 dk'dan uzun hatayı düşük görür
        return h

    @app.post("/api/start", dependencies=[guard])
    def start(request: Request, resp: Response, body: dict | None = Body(default=None)):
        _tv_cors(request, resp)  # TV kumandasi (v10)
        spec = (body or {}).get("source") or "ps5"
        if getattr(request.state, "tv_istisna", False):
            spec = "ps5"  # sifresiz TV IP'si kaynak secemez (IP taklidine karsi etkiyi daralt)
        if spec != "ps5":
            kind, _, arg = spec.partition(":")
            if kind not in ("video", "klasor") or not arg:
                raise HTTPException(400, "source: ps5 | video:<dosya> | klasor:<dizin>")
            # yalnız data/media altı (göreli yol oraya göre); ../ ve symlink realpath ile çözülür
            media = os.path.realpath(eng.data_dir / "media")
            real = os.path.realpath(os.path.join(media, arg))
            if not real.startswith(media + os.sep):
                raise HTTPException(400, "Dosya data/media altında olmalı")
            spec = f"{kind}:{real}"
        try:
            eng.start(spec)
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        return eng.state()

    @app.post("/api/stop", dependencies=[guard])
    def stop(request: Request, resp: Response):
        _tv_cors(request, resp)
        if not eng.stop(manual=True):
            resp.status_code = 202  # işçi 30 sn'de durmadı, hâlâ duruyor
        return eng.state()

    @app.get("/api/settings")
    def get_settings(request: Request, resp: Response):
        _tv_cors(request, resp)  # TV stil ve HDMI girişini okur
        resp.headers["Cache-Control"] = "no-store"  # yanıt oturuma/IP'ye göre değişir
        d = eng.settings.public()
        if not auth.ok(request):  # şifresiz istekte bildirim konusu ve anahtar ipucu yok
            d.pop("notify", None)
            d.pop("anthropic_api_key", None)
        return d

    @app.put("/api/settings", dependencies=[guard])
    async def put_settings(body: dict = Body(...)):
        if isinstance(body.get("style"), dict):  # isim renkleri profilde; panelin bayat kopyası ezmesin
            body["style"].pop("name_colors", None)
        old_style, old_phone = dict(eng.settings["style"]), copy.deepcopy(eng.settings["phone_region"])
        old_areas = copy.deepcopy(eng.settings["areas"])
        try:
            eng.settings.update(body)
        except ValueError as e:
            raise HTTPException(400, str(e))
        eng.stab.wait = eng.phone_stab.wait = eng.settings["wait_ms"] / 1000
        for z in eng.zones:
            z["st"].wait = eng.stab.wait
        await style_changed(old_style, old_phone, old_areas)
        return eng.settings.public()

    async def style_changed(old_style, old_phone=None, old_areas=None):
        if eng.settings["style"] != old_style:
            await eng.broadcast({"type": "style", **eng.settings["style"]})
        if old_phone and eng.settings["phone_region"] != old_phone:  # eski yerdeki yama/çeviri oyunu maskelemesin
            await eng.reset_phone()
        if old_areas is not None and eng.settings["areas"] != old_areas:
            await eng.reset_zones()

    @app.get("/api/profiles")
    def get_profiles():
        return eng.settings.profiles()

    @app.put("/api/profiles/{name}", dependencies=[guard])
    async def put_profile(name: str, body: dict = Body(...)):
        old, old_phone = dict(eng.settings["style"]), copy.deepcopy(eng.settings["phone_region"])
        old_areas = copy.deepcopy(eng.settings["areas"])
        try:
            eng.settings.put_profile(name, body)
        except ValueError as e:
            raise HTTPException(400, str(e))
        await style_changed(old, old_phone, old_areas)
        return eng.settings.profiles()

    @app.delete("/api/profiles/{name}", dependencies=[guard])
    async def delete_profile(name: str):
        old, old_phone = dict(eng.settings["style"]), copy.deepcopy(eng.settings["phone_region"])
        old_areas = copy.deepcopy(eng.settings["areas"])
        try:
            eng.settings.delete_profile(name)
        except KeyError:
            raise HTTPException(404, "Profil yok")
        except ValueError as e:
            raise HTTPException(400, str(e))
        await style_changed(old, old_phone, old_areas)
        return eng.settings.profiles()

    @app.post("/api/profiles/{name}/activate", dependencies=[guard])
    async def activate_profile(name: str):
        old, old_phone = dict(eng.settings["style"]), copy.deepcopy(eng.settings["phone_region"])
        old_areas = copy.deepcopy(eng.settings["areas"])
        try:
            eng.settings.activate(name)
        except KeyError:
            raise HTTPException(404, "Profil yok")
        await style_changed(old, old_phone, old_areas)
        return eng.settings.profiles()

    test_timers = {}  # alan -> bekleyen deneme altyazısı silme zamanlayıcısı

    @app.post("/api/test-sub", dependencies=[guard])
    async def test_sub(body: dict | None = Body(default=None)):
        b = {k: v for k, v in (body or {}).items() if k in TEST_SUB and isinstance(v, str) and v}
        area = "phone" if (body or {}).get("area") == "phone" else "main"
        msg = {"type": "sub", "area": area, "id": 0, **(b if b.get("tr") else TEST_SUB), "ts": time.time()}
        msg.setdefault("speaker", None)
        msg.setdefault("src", "")
        await eng.broadcast(msg)
        def expire():  # bu arada canlı altyazı/balon geldiyse onu silme
            if not (eng.phone_stab.live if area == "phone" else eng.last_sub or eng._covered):
                asyncio.ensure_future(eng.broadcast({"type": "clear", "area": area}))
        if old := test_timers.pop(area, None):  # yeni deneme gelince eskisinin süresi onu silmesin
            old.cancel()
        test_timers[area] = asyncio.get_running_loop().call_later(TEST_SUB_S, expire)
        return msg

    @app.get("/api/frame.jpg")
    def frame():
        if eng.last_frame is None:
            raise HTTPException(404, "Henüz kare yok")
        ok, buf = cv2.imencode(".jpg", eng.last_frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return Response(buf.tobytes(), media_type="image/jpeg")

    @app.get("/api/history")
    def history(limit: int = 50):
        return {"entries": eng.cache.history(max(1, min(limit, 500)))}

    @app.get("/api/history/speakers")
    def history_speakers():
        return {"speakers": eng.cache.speakers()}

    @app.put("/api/history/{sid}", dependencies=[guard])
    def fix_history(sid: int, body: dict = Body(...)):
        tr = body.get("tr")
        if not isinstance(tr, str) or not 1 <= len(tr.strip()) <= 500:
            raise HTTPException(400, "tr 1-500 karakterlik metin olmalı")
        if not eng.cache.correct(sid, tr.strip()):
            raise HTTPException(404, "Kayıt yok")
        return {"ok": True}

    @app.post("/api/history/{sid}/retranslate", dependencies=[guard])
    async def retranslate_history(sid: int):
        src = eng.cache.history_src(sid)
        if src is None:
            raise HTTPException(404, "Kayıt yok")
        if eng.cache.override(src) is not None:  # elle düzeltme ezilmesin
            raise HTTPException(409, "Elle düzeltilmiş çeviri yeniden çevrilmez")
        tr = await eng.translator.retranslate(src)
        if not tr:
            raise HTTPException(502, "Yeniden çevrilemedi")
        if not eng.cache.set_history_tr(sid, tr):  # Claude beklenirken elle düzeltme kaydedilmiş olabilir
            raise HTTPException(409, "Elle düzeltilmiş çeviri yeniden çevrilmez")
        return {"tr": tr}

    @app.get("/api/ps5/discover", dependencies=[guard])  # yan etkili (süreç + UDP): başka site tetiklemesin
    async def ps5_discover():
        if not shutil.which(source.grab_bin()):
            raise HTTPException(503, "ps5grab bulunamadı")
        host = eng.settings["ps5"]["host"]
        found = await asyncio.to_thread(source.discover, host)
        if not found and host:  # verilen adreste yoksa yayınla da dene
            found = await asyncio.to_thread(source.discover, "")
        return {"consoles": found}

    @app.post("/api/ps5/register", dependencies=[guard])
    async def ps5_register(body: dict = Body(...)):
        pin, acc = str(body.get("pin", "")).strip(), str(body.get("account_id", "")).strip()
        host = eng.settings["ps5"]["host"]
        if not re.fullmatch(r"\d{8}", pin):
            raise HTTPException(400, "PIN 8 haneli olmalı")
        if not re.fullmatch(r"[A-Za-z0-9+/=_-]{4,64}", acc):
            raise HTTPException(400, "account_id base64 olmalı")
        if not host:
            raise HTTPException(400, "Önce PS5 adresini ayarla")
        if not shutil.which(source.grab_bin()):
            raise HTTPException(503, "ps5grab bulunamadı")
        out = eng.data_dir / "regist.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        r = await asyncio.to_thread(subprocess.run, [source.grab_bin(), "register", "--host", host,
                                    "--account-id", acc, "--pin", pin, "--out", str(out)],
                                    capture_output=True, text=True, timeout=60, umask=0o077)  # dosya baştan 600
        if r.returncode != 0:
            last = (r.stderr.strip().splitlines() or ["?"])[-1]
            known = last.startswith(REGISTER_MSGS)  # ham chiaki logu anahtar içerebilir: ne yanıta ne loga gider
            log.warning("ps5 kayıt hatası (kod %s): %s", r.returncode, last[:200] if known else "(bilinmeyen çıktı)")
            raise HTTPException(502, "Kayıt başarısız: " + (last[:200] if known else "ayrıntı için sunucu logu"))
        os.chmod(out, 0o600)  # regist anahtarı içeriyor
        return {"ok": True}

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        if not ws_origin_ok(sock.headers.get("origin"), hosts, _tv(sock) or auth.session(sock)):
            await sock.close(code=1008)  # accept öncesi kapatma = HTTP 403
            return
        await sock.accept()
        eng.clients.add(sock)
        try:
            await sock.send_text(json.dumps({"type": "style", **eng.settings["style"]}, ensure_ascii=False))
            await sock.send_text(json.dumps({"type": "status", **eng.status}, ensure_ascii=False))
            # yama + o yamanın key'ini taşıyan altyazı; eski satırın altyazısı yeni satırın yerine gönderilmez
            lc = eng.last_cover and eng.last_cover[1]
            if lc:
                await sock.send_text(json.dumps(lc, ensure_ascii=False))
            if eng.last_sub and (not lc or eng.last_sub.get("key") == lc.get("key")):
                await sock.send_text(json.dumps(eng.last_sub, ensure_ascii=False))
            while True:
                try:
                    m = json.loads(await sock.receive_text())
                except ValueError:
                    continue
                if isinstance(m, dict) and m.get("type") == "hello":
                    (eng.tv_socks.add if m.get("client") == "tv" else eng.tv_socks.discard)(sock)
        except WebSocketDisconnect:
            pass
        finally:
            eng.clients.discard(sock)
            eng.tv_socks.discard(sock)

    # panel index.html göreli yollar kullanıyor (css/..., js/...): kökten de servis et; en sonda, API'yi gölgelemez
    app.mount("/", StaticFiles(directory=STATIC, check_dir=False), name="root-static")
    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
# çalıştırma: uvicorn --factory main:create_app --host 0.0.0.0 --port 8090
