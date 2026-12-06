"""ntfy bildirimleri ve sağlık sayaçları. Yayın token'ı koda yazılmaz: dosyadan okunur, loglanmaz."""
import logging
import os
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger("altyazi.notify")
NTFY_URL = os.environ.get("NTFY_URL", "http://127.0.0.1:2586")  # konteyner host ağında
LONG_ERROR_S = 300
COOLDOWN_S = 3600


def token_file(data_dir: Path) -> Path:
    return Path(os.environ.get("NTFY_TOKEN_FILE") or Path(data_dir) / "ntfy-token")


class Notifier:
    def __init__(self, settings, token_path: Path, send=None):
        self.s, self.token_path = settings, Path(token_path)
        # varsayılan gönderim ayrı iş parçacığında: boru hattı ağ yüzünden beklemesin
        self._send = send or (lambda *a: threading.Thread(target=self._post, args=a, daemon=True).start())
        self.last = {}
        self.errors = 0
        self.problem_since = None
        self.last_error = ""
        self.prev = "idle"

    def notify(self, key, title, msg, cooldown=COOLDOWN_S) -> bool:
        cfg = self.s["notify"]
        now = time.monotonic()
        if not cfg["enabled"] or (key in self.last and now - self.last[key] < cooldown):
            return False
        self.last[key] = now
        self._send(cfg["topic"], title, msg)
        return True

    def _post(self, topic, title, msg):
        try:
            token = self.token_path.read_text().strip()
        except OSError:
            log.warning("ntfy token dosyası okunamadı: %s", self.token_path)
            return
        # başlıkta Türkçe harf var: HTTP başlığı yerine sorgu parametresi
        url = f"{NTFY_URL}/{topic}?" + urllib.parse.urlencode({"title": title})
        req = urllib.request.Request(url, data=msg.encode(), headers={"Authorization": f"Bearer {token}"})
        try:
            urllib.request.urlopen(req, timeout=10).close()
        except Exception as e:
            log.warning("ntfy gönderilemedi: %s", type(e).__name__)

    def on_status(self, state, detail, source=""):
        if state == "error":
            self.errors += 1
            self.last_error = detail
            self.problem_since = self.problem_since or time.monotonic()
        elif state == "streaming" and self.prev != "streaming" and source == "ps5":
            self.notify("start", "Altyazı başladı", f"PS5 bağlandı: {detail}", cooldown=600)
        self.prev = state

    def ok(self):
        """Sorun yalnız işlenen karede ya da gerçek oturum sonunda biter; durum adları (yeniden başlatmanın
        'idle'ı, oturum başının 'streaming'i) kalıcı hatayı sıfırlamasın."""
        self.problem_since = None

    def error_for(self, now=None) -> float:
        return 0.0 if self.problem_since is None else (now or time.monotonic()) - self.problem_since

    def tick(self, now=None):
        if self.error_for(now) >= LONG_ERROR_S:
            self.notify("long-error", "Altyazı: 5 dakikadır hata", self.last_error)

    def check_cost(self, month_usd: float):
        limit = self.s["notify"]["cost_limit_usd"]
        if limit and month_usd >= limit:
            self.notify("cost-" + time.strftime("%Y-%m"), "Altyazı: aylık maliyet eşiği",
                        f"Bu ay tahmini ${month_usd:.2f} (eşik ${limit:g})", cooldown=float("inf"))
