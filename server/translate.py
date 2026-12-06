"""Çeviri: Claude (önbellek + prompt caching), yedek yerel CTranslate2 (opus-mt en-tr)."""
import asyncio
import hashlib
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

import anthropic
try:  # anthropic 2.x httpx2 kullanır (canlı imaj); test imajında httpx
    import httpx2 as httpx
except ImportError:
    import httpx

log = logging.getLogger("altyazi.translate")
LANGS = {"en": "English", "tr": "Turkish", "es": "Spanish", "de": "German", "fr": "French"}
NOISE = "-"
STALE, REFUSED = object(), object()  # _claude: istek artık istenmiyor | model reddetti
# olcum/olc.py --sira 1 vs 2 (sahte Claude 0.6-1.1 sn): istek kuyrukta bekleme p90 453 -> 120 ms, yayın p90 1361 -> 1179 ms,
# API çağrısı aynı (123); gerçek API'de aynı anda 2 istek tekinden yavaş değil (olcum/claude_gecikme.py: 711 vs 733 ms)
CLAUDE_PARALLEL = 2
BREAKER_S = 30  # Claude hatasından sonra bu kadar sn yerel motor önce (yerel varsa): kesintide sıra beklemesin


EXAMPLES = [  # uydurma örnekler: olcum/ceviri/set.json'daki satırlar değil
    ("Grab the bag, Lucia!", "Çantayı al, Lucia!"),
    ("Kick their asses, boys!", "Dağıtın onları, çocuklar!"),
    ("Follow Cal", "Cal'i takip et"),
    ("Cal, you seeing this shit?", "Cal, şu boku görüyor musun?"),
    ("Watch your fuckin' mouth, man.", "Ağzını topla lan."),
    ("Nah, we good. We good.", "Yok, sorun yok. Sorun yok."),
    ("Lose the cops\nGo, go, go!", "Polisleri atlat\nBas, bas, bas!"),
    ("You gonna pay me or what?", "Paramı verecek misin, vermeyecek misin?"),
    ("My bad, my bad.", "Pardon, pardon."),
    ("Gonna need a bigger boat, huh?", "Daha büyük bir tekne lazım olacak, ha?"),
    ("Pick up Jason", "Jason'ı al"),
    ("Jason! Behind you!", "Jason! Arkanda!"),
]


def build_system(s) -> str:
    src, tgt = LANGS.get(s["source_lang"], s["source_lang"]), LANGS.get(s["target_lang"], s["target_lang"])
    parts = [
        f"You translate live video game subtitles from {src} to {tgt}. Game: {s['game_name']}.",
        "The input is raw OCR of the screen. It can contain misread letters ('Vice Beao' = 'Vice Beach', "
        "'Dh, shit' = 'Oh, shit'), a lost first letter ('eah' = 'Yeah', 'ocal' = 'Local') or stray junk "
        "tokens. Fix these silently and translate what the character actually said.",
        "Rules:",
        "- Reply with the translation only: no quotes, notes, alternatives or the original text.",
        f"- Natural, spoken {tgt}, the way people really talk. Keep the tone, slang and swearing level.",
        # olcum/ceviri: 3 varyant x 100 gerçek GTA 6 satırı, kör puanlamada kazanan (kural + örnek; >512 token,
        # prompt caching devreye girer). 'Kick his ass, Jason!' -> 'Jason'ı dövelim!' hatasına karşı ilk iki kural.
        "- Keep the speech act: an order stays an order, a question stays a question. Orders to one person use the "
        "informal singular imperative ('Get in!' = 'Bin!', 'Cover me!' = 'Koru beni!'); never turn an order into "
        "'let's' (-elim/-alım) unless the English says 'let's'.",
        "- A name set off by a comma ('..., Lucia!', 'Jason, ...') is the person being spoken to: keep it bare at "
        "the same place, no suffix. Only a name that is the object of the verb takes a suffix ('Find Lucia' = "
        "'Lucia'yı bul'). 'his/her/him/them' is a third person, not the addressee.",
        "- Slang and idioms by meaning, never word for word: use what a Turkish player would say "
        "('kick someone's ass' = 'dövmek, pataklamak'; 'get him' = 'yakala onu'; 'my bad' = 'pardon'; "
        "'dude/bro/man' = 'dostum/kanka' or drop it). Swearing stays swearing, at the same strength.",
        "- Subtitles are read in a second or two: be at most as long as the English, drop filler words.",
        "- Keep names of people, places, brands, vehicles and gangs as they are (Jason, Lucia, Vice City, "
        "Leonida, Tulip). In Turkish, put suffixes after an apostrophe (Lori'yi, Brian'la).",
        "- A newline can separate two speakers or a mission objective (short UI order, e.g. 'Lose the cops' = "
        "'Polisleri atlat'); translate each line and keep the newline.",
        f"- If the input has no real words (only OCR noise), reply with a single '{NOISE}'.",
        "Examples:",
        *[f"{e} => {t}" for e, t in EXAMPLES],
    ]
    if s["glossary"]:
        parts.append("Glossary (always use these):")
        parts += [f"- {k} = {v}" for k, v in sorted(s["glossary"].items())]
    if s["instruction"].strip():
        parts.append("Extra instructions from the player: " + s["instruction"].strip())
    return "\n".join(parts)


# model çeviri yerine açıklama yazdı ('183 SOUTH' -> 'The input is an OCR fragment...', 2026-12-06 gerçek deneme)
_META = re.compile(r"\b(?:the input|the text|OCR|fragment|I cannot|I can't|appears to be|looks like|context|"
                   r"translat\w*|as shown)\b", re.I)


def suspect(src: str, tr: str, context: list, target: str) -> bool:
    """Gösterilmeyecek (önbelleğe de yazılmayacak) model çıktısı: İngilizce açıklama, kısa girdiden uzun uydurma
    ('ested' -> 'İlerlemenizin kaydedilmemiş kısmı...'), girdide olmayıp bağlamda olan sayı (bağlamdan uydurma)."""
    if target != "en" and _META.search(tr):
        return True
    if len(src) < 15 and len(tr) > max(3 * len(src), len(src) + 12):
        return True
    nums = set(re.findall(r"\d+", tr)) - set(re.findall(r"\d+", src))
    return bool(nums & set(re.findall(r"\d+", " ".join(context))))


HISTORY_MAX, HISTORY_TRIM_EVERY = 5000, 100


class Cache:
    """sqlite: aynı metin (aynı sistem talimatıyla) API'ye ikinci kez gitmez. Geçmiş de burada."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock, self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS tr (k TEXT PRIMARY KEY, tr TEXT)")
            self.db.execute("CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                            " ts REAL, speaker TEXT, src TEXT, tr TEXT, engine TEXT)")
            # elle düzeltmeler: anahtar yalnız normalleşmiş İngilizce (sözlük/talimat/model değişince kaybolmasın)
            self.db.execute("CREATE TABLE IF NOT EXISTS ovr (n TEXT PRIMARY KEY, tr TEXT)")
            if "area" not in [r[1] for r in self.db.execute("PRAGMA table_info(history)")]:  # sürüm 2
                self.db.execute("ALTER TABLE history ADD COLUMN area TEXT DEFAULT 'main'")

    @staticmethod
    def norm(src: str) -> str:
        return "\n".join(" ".join(ln.split()) for ln in src.lower().splitlines())  # satır sonları anlamlı

    @staticmethod
    def key(system: str, model: str, src: str) -> str:
        return hashlib.sha256(f"{model}\0{system}\0{Cache.norm(src)}".encode()).hexdigest()

    def override(self, src):
        with self.lock:
            row = self.db.execute("SELECT tr FROM ovr WHERE n=?", (Cache.norm(src),)).fetchone()
        return row[0] if row else None

    def correct(self, sid: int, tr: str) -> bool:
        """Geçmiş satırının çevirisini düzeltir; aynı İngilizce cümle bundan sonra hep bu çeviriyle gelir."""
        with self.lock, self.db:
            row = self.db.execute("SELECT src FROM history WHERE id=?", (sid,)).fetchone()
            if not row:
                return False
            self.db.execute("UPDATE history SET tr=? WHERE id=?", (tr, sid))
            self.db.execute("INSERT OR REPLACE INTO ovr VALUES (?,?)", (Cache.norm(row[0]), tr))
        return True

    def history_src(self, sid: int):
        with self.lock:
            row = self.db.execute("SELECT src FROM history WHERE id=?", (sid,)).fetchone()
        return row[0] if row else None

    def set_history_tr(self, sid: int, tr: str) -> bool:
        """Geçmiş çevirisini yazar; elle düzeltme varsa (yeniden çevirirken kaydedilmiş olabilir) yazmaz -> False."""
        with self.lock, self.db:
            row = self.db.execute("SELECT src FROM history WHERE id=?", (sid,)).fetchone()
            if not row or self.db.execute("SELECT 1 FROM ovr WHERE n=?", (Cache.norm(row[0]),)).fetchone():
                return False
            self.db.execute("UPDATE history SET tr=? WHERE id=?", (tr, sid))
        return True

    def speakers(self):
        with self.lock:
            rows = self.db.execute("SELECT speaker, COUNT(*) FROM history WHERE speaker IS NOT NULL AND speaker<>''"
                                   " GROUP BY speaker ORDER BY COUNT(*) DESC LIMIT 100").fetchall()
        return [{"name": n, "count": c} for n, c in rows]

    def get(self, k):
        with self.lock:
            row = self.db.execute("SELECT tr FROM tr WHERE k=?", (k,)).fetchone()
        return row[0] if row else None

    def put(self, k, tr):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO tr VALUES (?,?)", (k, tr))

    def add_history(self, ts, speaker, src, tr, engine, area="main") -> int:
        with self.lock, self.db:
            sid = self.db.execute("INSERT INTO history (ts,speaker,src,tr,engine,area) VALUES (?,?,?,?,?,?)",
                                  (ts, speaker, src, tr, engine, area)).lastrowid
            if sid % HISTORY_TRIM_EVERY == 0:  # ucuz temizlik: tablo sınırsız büyümesin (ovr'ye dokunulmaz)
                self.db.execute("DELETE FROM history WHERE id <= ?", (sid - HISTORY_MAX,))
            return sid

    def history(self, limit=50):
        with self.lock:
            rows = self.db.execute("SELECT id,speaker,src,tr,ts,area FROM history ORDER BY id DESC LIMIT ?",
                                   (limit,)).fetchall()
        return [dict(zip(("id", "speaker", "src", "tr", "ts", "area"), r)) for r in rows]


class LocalEngine:
    """CTranslate2 + Helsinki-NLP/opus-mt-tc-big-en-tr. Model yoksa available=False (indir_yerel_model.sh)."""

    def __init__(self, model_dir: Path):
        self.available = False
        self.reason = ""
        try:
            import ctranslate2
            import sentencepiece as spm

            if not (model_dir / "model.bin").exists():
                raise FileNotFoundError(f"{model_dir} yok")
            self.tr = ctranslate2.Translator(str(model_dir), device="cpu", inter_threads=1)
            self.sp_src = spm.SentencePieceProcessor(model_file=str(model_dir / "source.spm"))
            self.sp_tgt = spm.SentencePieceProcessor(model_file=str(model_dir / "target.spm"))
            self.available = True
        except Exception as e:  # kurulu değil ya da model indirilmemiş
            self.reason = str(e)

    def translate(self, text: str) -> str:
        out = []
        for line in text.split("\n"):
            toks = self.sp_src.encode(line, out_type=str) + ["</s>"]
            hyp = self.tr.translate_batch([toks], beam_size=2, max_decoding_length=200)[0].hypotheses[0]
            out.append(self.sp_tgt.decode(hyp))
        return "\n".join(out)


class Translator:
    def __init__(self, settings, cache: Cache, local: LocalEngine, client_factory=None):
        self.s, self.cache, self.local = settings, cache, local
        self._factory = client_factory or (lambda key: anthropic.AsyncAnthropic(
            api_key=key, timeout=8.0, max_retries=1,
            # varsayılan 5 sn boşta bağlantıyı kapatıyor; satır arası çoğu zaman 2-7 sn: TLS el sıkışması (~50 ms) tekrarlanmasın
            http_client=anthropic.DefaultAsyncHttpxClient(limits=httpx.Limits(
                max_connections=10, max_keepalive_connections=4, keepalive_expiry=120))))
        self._clients = {}
        self._inflight = {}  # önbellek anahtarı -> süren çeviri (erken başlayanı gerçek istek bekler)
        self._sem = asyncio.Semaphore(CLAUDE_PARALLEL)  # spekülatif istek gerçek isteği sırada bekletmesin
        self._claude_down_until = 0.0
        self.times = {}  # önbellek anahtarı -> (istek gönderildi, cevap geldi), loop saati; gecikme ölçümü (timing)

    def _client(self):
        key = self.s.api_key
        if not key:
            return None
        if key not in self._clients:
            self._clients = {key: self._factory(key)}
        return self._clients[key]

    def local_ok(self) -> bool:
        # opus-mt-tc-big-en-tr yalnız en->tr çevirir
        return self.local.available and (self.s["source_lang"], self.s["target_lang"]) == ("en", "tr")

    def _req(self, system, user, max_tokens):
        return dict(model=self.s["claude_model"], max_tokens=max_tokens,
                    thinking={"type": "disabled"},  # gecikme: altyazı hızlı çıkmalı
                    system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                    messages=[{"role": "user", "content": user}])

    async def warm(self):
        """Oturum başında max_tokens=0 isteği (çıktı token'ı yok): bağlantıyı (TLS) önceden açar; sistem
        talimatı önbellek alt sınırını (Haiku 5.5: 512 token) geçiyorsa önbelleğe de yazar. Hata önemsiz."""
        client = self._client()
        if client is None or self.s["engine"] == "local":
            return
        try:
            async with self._sem:
                await client.messages.create(**self._req(build_system(self.s), "Translate:\nHi", 0))
        except anthropic.APIError as e:
            log.info("ısıtma başarısız: %s", e)

    async def _claude(self, src: str, context: list, system: str, wanted=None, k=None):
        client = self._client()
        if client is None:
            return None
        user = (("Previous lines (context only: never translate, repeat or add them to your reply):\n" + "\n".join(context) + "\n\n") if context else "") \
            + "Translate:\n" + src
        try:
            async with self._sem:
                if wanted and not wanted():  # sırada beklerken yerini yeni satıra bıraktı: API'ye gitme
                    return STALE
                loop = asyncio.get_running_loop()
                t0 = loop.time()
                r = await client.messages.create(**self._req(system, user, 400))
                if len(self.times) > 100:  # okunmayan (boşa giden spekülatif) kayıtlar birikmesin
                    self.times.clear()
                self.times[k] = (t0, loop.time())
        except anthropic.APIError as e:
            log.warning("Claude hatası: %s", e)
            self._claude_down_until = time.monotonic() + BREAKER_S
            return None
        if r.stop_reason == "refusal":
            return REFUSED
        text = "".join(b.text for b in r.content if b.type == "text").strip()
        # belirsiz OCR satırında model akıl yürütmesini yazıp çeviriyi boş satırdan sonra veriyor (olcum/ceviri, 'cean
        # each'); çeviride iki konuşmacı tek '\n' ile ayrılır, boş satır hiç olmaz: son paragrafı al
        text = text.rsplit("\n\n", 1)[-1].strip().strip('"“”')
        return text or None

    def prefetch(self, src: str, context: list):
        """Spekülatif çeviri: metin kararlı sayılmadan başlatılır, yalnız boş istek yeri varsa (sırayı tıkamasın).
        Sonuç önbelleğe girer; metin sonra değişirse kullanılmaz (boşa giden istek)."""
        system = build_system(self.s)
        k = Cache.key(system, self.s["claude_model"], src)
        if (k in self._inflight or self._sem.locked() or self.cache.override(src) is not None or self.s["engine"] == "local" or self._client() is None
                or self.cache.get(k) is not None):
            return
        self._start(k, src, context, system)

    def _start(self, k, src, context, system, wanted=None):
        task = asyncio.ensure_future(self._fetch(k, src, context, system, wanted))
        self._inflight[k] = task
        task.add_done_callback(lambda _: self._inflight.pop(k, None))
        return task

    def timing(self, src: str):
        """Bu metnin son Claude isteği: (gönderildi, cevap geldi) loop saatiyle; önbellekten geldiyse None."""
        return self.times.pop(Cache.key(build_system(self.s), self.s["claude_model"], src), None)

    def hybrid_ok(self) -> bool:
        """Sözleşme v11: Claude beklenirken yerel çeviri önce gösterilir (Claude kesintideyse _fetch zaten yerel önce)."""
        return (self.s["hybrid"] and self.s["engine"] != "local" and self.local_ok() and self._client() is not None
                and time.monotonic() >= self._claude_down_until)

    async def translate(self, src: str, context: list, wanted=None, early=None):
        """-> (çeviri, motor) | (None, 'noise'|'none'|'refused'|'stale'). Çeviri yoksa kaynak gösterilmez.
        wanted(): False dönerse istek sırası gelince API'ye gitmez (bayat satır).
        early(yerel): hibritte önbellek ıskasında Claude beklenirken yerel çeviriyle çağrılır; dönüş yine Claude'unki."""
        system = build_system(self.s)
        k = Cache.key(system, self.s["claude_model"], src)
        hit = self.cache.override(src)  # elle düzeltme her şeyden önce
        if hit is not None:
            return hit, "cache"  # elle yazılan "-" NOISE sayılmaz
        hit = self.cache.get(k)
        if hit is not None:
            return (None, "noise") if hit == NOISE else (hit, "cache")
        # aynı metnin süren (spekülatif) çevirisi varsa ona katıl
        task = self._inflight.get(k)
        cur = task or self._start(k, src, context, system, wanted)
        if early is not None and self.hybrid_ok():
            loc = await asyncio.to_thread(self.local.translate, src)
            if loc and not cur.done():  # Claude yerelden önce bittiyse yerel hiç gösterilmez
                await early(loc)
        r = await cur
        if task and r[1] == "stale" and (wanted is None or wanted()):  # katıldığımız istek bayattı, biz değiliz
            r = await self._start(k, src, context, system, wanted)
        return r

    async def retranslate(self, src: str):
        """Önbelleği atlar; normal motor seçimi ve yedek sırasıyla yeniden çevirir (Claude sonucu önbelleğe yazılır). Alınamazsa None."""
        system = build_system(self.s)
        tr, engine = await self._fetch(Cache.key(system, self.s["claude_model"], src), src, [], system)
        return tr if engine in ("claude", "local") else None

    async def _fetch(self, k, src, context, system, wanted=None):
        order = ["claude", "local"] if self.s["engine"] != "local" else ["local", "claude"]
        if self.local_ok() and time.monotonic() < self._claude_down_until:
            order = ["local", "claude"]
        refused = False
        for eng in order:
            if eng == "claude":
                tr = await self._claude(src, context, system, wanted, k)
                if tr is STALE:
                    return None, "stale"
                refused = tr is REFUSED
                if tr and not refused:
                    if tr != NOISE and suspect(src, tr, context, self.s["target_lang"]):
                        log.info("şüpheli çeviri gösterilmedi: %r -> %r", src, tr[:80])
                        return None, "noise"
                    self.cache.put(k, tr)  # yalnız Claude sonucu kalıcı; yerel çeviri sonra Claude'la iyileşsin
                    return (None, "noise") if tr == NOISE else (tr, "claude")
            elif self.local_ok():
                tr = await asyncio.to_thread(self.local.translate, src)
                if tr:
                    return tr, "local"
        return None, "refused" if refused else "none"
