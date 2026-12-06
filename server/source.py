"""Kare kaynakları: ps5 (ps5grab | ffmpeg), video:<dosya>, klasor:<dizin>.

Her kaynak frames(stop) üretecidir; (BGR 720x1280 kare, zaman) verir.
Canlı kaynaklarda yalnız en son kare işlenir (OCR yavaşlarsa gecikme birikmesin).
"""
import json
import logging
import os
import re
import select
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("altyazi.source")
W, H, FPS = 1280, 720, 6  # olcum/: 4 -> 6 fps ortanca gecikme 0.70 -> 0.53 sn, OCR ~120 ms/kare yetişiyor
FRAME_BYTES = W * H * 3
# fps süzgeci yok: ffmpeg 5.1'de fps=6 (select de) kareyi ~130-170 ms geç veriyordu (olcum/kare_gecikme.py: AU yazılışından
# karenin gelişine ortanca 263 -> 96 ms); ffmpeg her kareyi verir, örnekleme _Latest.frames'te (FPS)
FFMPEG_OUT = ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-loglevel", "error", "-"]

# ham H.264/HEVC boruda ffmpeg ilk kareyi vermeden 5 MB / 5 sn akış okuyup inceliyordu (açılışta kareler topluca geliyordu)
LOW_PROBE = ["-probesize", "32", "-analyzeduration", "0"]  # -fflags nobuffer ile hiç kare gelmiyor (5.1)


class _Latest:
    """Borudan kareleri okuyan iş parçacığı; yalnız son kareyi tutar."""

    def __init__(self, pipe):
        self.pipe, self.frame, self.seq, self.eof = pipe, None, 0, False
        self.cv = threading.Condition()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            buf = self.pipe.read(FRAME_BYTES)
            if not buf or len(buf) < FRAME_BYTES:
                break
            with self.cv:
                self.frame = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
                self.seq += 1
                self.cv.notify_all()
        with self.cv:
            self.eof = True
            self.cv.notify_all()

    def frames(self, stop, stall_s=None):
        """stall_s=(ilk kare, sonraki) sn: bu kadar kare gelmezse biter (boru açık ama akış donmuş)."""
        seen, last, sent = 0, time.monotonic(), 0.0
        while not stop.is_set():
            with self.cv:
                self.cv.wait_for(lambda: self.seq != seen or self.eof, timeout=0.5)
                if self.seq == seen:
                    if self.eof or (stall_s and time.monotonic() - last > stall_s[seen > 0]):
                        return
                    continue
                seen, f = self.seq, self.frame
            last = time.monotonic()
            if last - sent < 1 / FPS - 0.017:  # FPS'ten sık kare OCR'a gitmez; tolerans: 30 fps akışta yarım kare
                continue
            sent = last
            yield f, last


def _kill(*procs):
    for p in procs:
        if p and p.poll() is None:
            p.kill()
            p.wait()


def video_frames(path: str, stop, realtime=True):
    if not Path(path).is_file():
        raise FileNotFoundError(path)
    cmd = ["ffmpeg", *(["-re"] if realtime else []), "-i", path, *FFMPEG_OUT]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    try:
        yield from _Latest(p.stdout).frames(stop)
        if not stop.is_set() and p.wait(timeout=10) != 0:  # EOF ama ffmpeg hata verdi
            raise RuntimeError(f"Video çözülemedi (ffmpeg çıkış kodu {p.returncode})")
    finally:
        _kill(p)


def folder_frames(path: str, stop):
    files = sorted(f for f in Path(path).iterdir() if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp"))
    if not files:
        raise FileNotFoundError(f"{path} içinde görüntü yok")
    for f in files:
        if stop.is_set():
            return
        img = cv2.imread(str(f))
        if img is None:
            continue
        if img.shape[:2] != (H, W):
            img = cv2.resize(img, (W, H))
        yield img, time.monotonic()
        stop.wait(1 / FPS)


STALL_S = (20, 10)  # ilk kare / sonraki kareler için en uzun sessizlik (sn)
BUSY_MSG = "PS5 başka bir Remote Play'e bağlı, PC'de CouchSubs'ı kapat"


def grab_bin():
    return os.environ.get("PS5GRAB", "ps5grab")


def discover(host: str = "", timeout: int = 2):
    """ps5grab discover [--host IP] -> [{"host","name","state"}]. Yayın güvenilmez; mümkünse host ver."""
    cmd = [grab_bin(), "discover", "--timeout", str(timeout)] + (["--host", host] if host else [])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 10)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("discover: %s", e)
        return []
    out = []
    for line in r.stdout.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


_SRCH = b"SRCH * HTTP/1.1\ndevice-discovery-protocol-version:00030010\n"
_scan_at = float("-inf")  # son tarama zamanı (monotonic)
SCAN_EVERY_S = 120


def scan_subnet(host: str, mac: str, wait: float = 1.5):
    """host'un /24'ündeki her IP'ye unicast SRCH gönder; host-id'si mac'e eşit PS5'in IP'sini ver (yayın ufw'ye takılır)."""
    norm = lambda m: re.sub(r"[^0-9a-f]", "", m.lower())
    want, prefix = norm(mac), host.rsplit(".", 1)[0]
    if not want or prefix.count(".") != 2:
        return None
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(0)  # ARP bekleyen IP'ler gönderimi bloklamasın
        for i in range(1, 255):
            for _ in range(20):  # gönderim tamponu dolarsa kısa bekleyip dene
                try:
                    s.sendto(_SRCH, (f"{prefix}.{i}", 9302))
                    break
                except BlockingIOError:
                    select.select([], [s], [], 0.3)
                except OSError:
                    break
        s.settimeout(0.3)
        end, found = time.monotonic() + wait, set()
        while time.monotonic() < end:  # pencerenin sonuna kadar: sahte yanıtçı da varsa görülsün
            try:
                data, addr = s.recvfrom(2048)
            except OSError:  # zaman aşımı
                continue
            m = re.search(rb"host-id:\s*([0-9A-Fa-f:\-]+)", data)
            if addr[1] == 9302 and addr[0].startswith(prefix + ".") and b"host-type:PS5" in data \
                    and m and norm(m.group(1).decode()) == want:
                found.add(addr[0])
    finally:
        s.close()
    if len(found) > 1:  # host-id herkese açık: başka cihaz taklit ediyor olabilir, regist anahtarı ona gitmesin
        log.warning("PS5 host-id'si birden çok adresten yanıt verdi, yeni adres kabul edilmedi: %s", sorted(found))
        return None
    return found.pop() if found else None


def _relocate(settings, regist, on_status):
    """PS5 bulunamadıysa (en çok 2 dk'da bir) alt ağı tara; mac eşleşen PS5'in yeni IP'sini ayara yaz."""
    global _scan_at
    if time.monotonic() - _scan_at < SCAN_EVERY_S:
        return None
    _scan_at = time.monotonic()
    try:
        new = scan_subnet(settings["ps5"]["host"], json.loads(Path(regist).read_text()).get("mac", ""))
    except (OSError, ValueError) as e:
        log.warning("tarama: %s", e)
        return None
    if new and new != settings["ps5"]["host"]:
        settings.update({"ps5": {"host": new}})
        on_status("connecting", f"PS5 yeni adreste bulundu: {new}")
    return new


def _ensure_awake(host, regist, stop, on_status, allow_wake=True, settings=None):
    """-> True hazır | False yeniden dene | None bekleme modunda ve uyandırma yok: oturum biter."""
    found = discover(host)
    if not found and settings is not None and (new := _relocate(settings, regist, on_status)):
        host = new
        found = discover(host)
    if not found:  # PS5 kapalı olması hata değil (README); yeniden denenir ama 5 dk hata alarmı çalmaz
        on_status("idle", f"PS5 ({host}) bulunamadı: kapalı mı ya da ağda değil mi?")
        return False
    if found[0].get("state") == "standby" and not allow_wake:
        on_status("idle", "PS5 bekleme modunda")
        return None
    if found[0].get("state") == "standby":
        on_status("connecting", "PS5 uyandırılıyor")
        try:
            subprocess.run([grab_bin(), "wake", "--host", host, "--regist", str(regist)],
                           capture_output=True, timeout=20)
        except subprocess.TimeoutExpired:
            pass
        for _ in range(15):  # açılması ~30 sn sürebilir
            if stop.wait(2):
                return False
            found = discover(host)
            if found and found[0].get("state") == "ready":
                return True
        on_status("error", "PS5 uyanmadı")
        return False
    return True


def ps5_frames(settings, data_dir: Path, stop, on_status, allow_wake=True):
    """discover -> (standby ise wake) -> ps5grab stream | ffmpeg. Kopunca 1,2,4..30 sn bekleyip yeniden dener."""
    backoff, awake = 1, None
    while not stop.is_set():
        host = settings["ps5"]["host"]
        regist = data_dir / "regist.json"
        wait = None
        if not shutil.which(grab_bin()):
            on_status("error", "ps5grab bulunamadı (imaja eklenmedi)")
        elif not host or not regist.exists():
            on_status("error", "PS5 adresi ya da kayıt (data/regist.json) yok: Ayar > PS5'te IP, Account-ID ve PIN ile bağla")
        elif (awake := _ensure_awake(host, regist, stop, on_status, allow_wake, settings)) is None:
            return
        elif awake:
            host = settings["ps5"]["host"]  # _ensure_awake yeni IP bulduysa güncellenmiştir
            on_status("connecting", f"PS5 {host} bağlanıyor")
            started = time.monotonic()
            got, busy, reason = yield from _ps5_once(grab_bin(), host, regist, stop, on_status)
            if got and time.monotonic() - started > 30:
                backoff = 1
            if stop.is_set():
                return
            if busy:
                on_status("error", BUSY_MSG)
                wait = 30  # başka oturum varken sık deneme yapma
            else:
                on_status("error", f"{reason[:200] or 'PS5 bağlantısı koptu'}; {backoff} sn sonra yeniden denenecek")
        if awake:  # uyandırma yalnız ilk bağlanmaya kadar: sonra kapanan PS5'i kullanıcı kapatmıştır
            allow_wake = False
        stop.wait(wait or backoff)
        backoff = min(backoff * 2, 30)


def _ps5_once(grab, host, regist, stop, on_status):
    """-> (kare geldi mi, 'already in use' mı, ps5grab'ın son hata satırı)"""
    g = subprocess.Popen([grab, "stream", "--host", host, "--regist", str(regist), "--res", "720", "--fps", "30"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    codec, busy, errs, ready = [], [], [], threading.Event()

    def read_err():  # ilk satır 'CODEC h264|hevc'; sonrası log
        for raw in g.stderr:
            line = raw.decode(errors="replace").strip()
            if not codec and line.startswith("CODEC "):
                codec.append(line.split()[1])
                ready.set()
            elif line:
                if "already in use" in line.lower():
                    busy.append(line)
                if line.startswith("HATA:") or not any(e.startswith("HATA:") for e in errs):
                    errs[:] = [line]  # son 'HATA:' satırı, yoksa son satır (panelde neden görünsün)
                log.info("ps5grab: %s", line)
        ready.set()

    t = threading.Thread(target=read_err, daemon=True)
    t.start()
    ff = None
    got = False
    try:
        for _ in range(40):  # 20 sn, durdurulunca hemen çık
            if ready.wait(0.5) or stop.is_set():
                break
        if stop.is_set() or not codec or codec[0] not in ("h264", "hevc"):
            t.join(timeout=2)
            return False, bool(busy), "".join(errs)
        # -threads 1: sözleşme v4 (Fable ölçümü, kod çözme gecikmesi ~0.5 sn azalır)
        ff = subprocess.Popen(["ffmpeg", "-threads", "1", *LOW_PROBE, "-f", codec[0], "-i", "-", *FFMPEG_OUT],
                              stdin=g.stdout, stdout=subprocess.PIPE)
        g.stdout.close()  # ffmpeg sahibi; ps5grab ölünce ffmpeg EOF alır
        for item in _Latest(ff.stdout).frames(stop, STALL_S):  # donan akış = kopma, yeniden bağlan
            if not got:
                got = True
                on_status("streaming", f"PS5 {host} ({codec[0]})")
            yield item
        if stop.is_set():  # durdurma: ps5grab'ı bekleme, finally hemen öldürür
            return got, bool(busy), "".join(errs)
        try:
            g.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        t.join(timeout=2)
        return got, bool(busy), "".join(errs)
    finally:
        _kill(ff, g)


def open_source(spec: str, settings, data_dir: Path, stop, on_status, allow_wake=True):
    if spec == "ps5":
        return ps5_frames(settings, data_dir, stop, on_status, allow_wake)
    kind, _, arg = spec.partition(":")
    if kind == "video" and arg:
        return video_frames(arg, stop)
    if kind == "klasor" and arg:
        return folder_frames(arg, stop)
    raise ValueError(f"bilinmeyen kaynak: {spec} (ps5 | video:<dosya> | klasor:<dizin>)")
