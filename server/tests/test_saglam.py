"""Sağlamlık: sahte ps5grab (olcum/sahte_ps5grab.sh) ile ps5 kaynağı uçtan uca; zombi/sızıntı denetimi.

Uzun oturum ölçümü varsayılan atlanır: ALTYAZI_UZUN=60 (dakika) ile çalışır, `-s` ile sonucu yazdırır.
"""
import gc
import os
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import source
from main import Engine, create_app
from settings import Settings

SAHTE = Path(__file__).resolve().parents[1] / "olcum" / "sahte_ps5grab.sh"


class SayanOcr:
    """OCR yerine: kareleri sayar; metin istenirse birkaç saniyede bir değişen satır döndürür."""

    def __init__(self, metin=False):
        self.n, self.metin, self.rows = 0, metin, []

    def read(self, img):
        self.n += 1
        return [f"LUCIA: Satir numarasi {self.n // 40 % 50}."] if self.metin and self.n % 40 < 30 else []


class Kimlik:
    async def translate(self, src, context, wanted=None):
        return src, "kimlik"

    def local_ok(self):
        return False


ONCEKI = set()  # başka testlerden kalanlar (ör. test_review_fixes'in yetim 'sleep'i) sayılmaz


def cocuklar():
    """Bu sürecin yeni çocukları (Docker'da pytest PID 1: yetim kalan süreçler de buraya düşer)."""
    out = []
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            stat = Path(f"/proc/{p}/stat").read_text()
        except OSError:
            continue
        state, ppid = stat.rsplit(")", 1)[1].split()[:2]
        if int(ppid) == os.getpid() and int(p) not in ONCEKI:
            out.append((int(p), state, stat.split("(")[1].split(")")[0]))
    return out


def bekle(kosul, sure=15.0):
    son = time.monotonic() + sure
    while time.monotonic() < son:
        if kosul():
            return True
        time.sleep(0.05)
    return kosul()


def yaz(d, ad, deger):
    (d / ad).write_text(deger)


def stream_sayisi(d):
    log = d / "cagrilar.log"
    return log.read_text().count("stream ") if log.exists() else 0


@pytest.fixture
def ps5(tmp_path, monkeypatch):
    ONCEKI.clear()
    ONCEKI.update(pid for pid, _, _ in cocuklar())
    monkeypatch.setenv("PS5GRAB", str(SAHTE))
    monkeypatch.setenv("SAHTE_PS5", str(tmp_path))
    (tmp_path / "regist.json").write_text("{}")
    yaz(tmp_path, "durum", "ready")
    yield tmp_path
    # her senaryodan sonra: ffmpeg/ps5grab ne çalışır ne zombi kalır
    assert bekle(lambda: not cocuklar(), 15), cocuklar()


@pytest.fixture
def uygulama(ps5, monkeypatch):
    monkeypatch.setattr(main, "AUTO_POLL_S", 0.2)
    eng = Engine(ps5, ocr=SayanOcr())
    with TestClient(create_app(eng)) as c:
        c.acik = []
        try:
            yield eng, c
        finally:  # açık WS kalırsa TestClient kapanışta sonsuza dek bekler
            for ws in c.acik:
                ws.__exit__(None, None, None)
    assert not eng.running()


def tv_bagla(c):
    ws = c.websocket_connect("/ws")
    ws.__enter__()
    c.acik.append(ws)
    ws.send_json({"type": "hello", "client": "tv"})
    return ws


def test_tv_baglaninca_otomatik_baslar_ps5_kapaninca_durur(uygulama, ps5):
    eng, c = uygulama
    time.sleep(0.5)
    assert not eng.running() and c.get("/api/state").json()["auto_wait"] == "tv"  # TV yokken başlamaz
    tv_bagla(c)
    assert bekle(lambda: eng.status["state"] == "streaming" and eng.ocr.n > 5), eng.status
    assert eng.auto_running
    yaz(ps5, "durum", "standby")
    assert bekle(lambda: not eng.running(), 15)
    assert eng.status == {"state": "idle", "detail": "Otomatik durdu: PS5 kapalı"}
    assert bekle(lambda: not cocuklar(), 15), cocuklar()


def test_elle_durdur_askiya_alir_ps5_kapanip_acilinca_yeniden_baslar(uygulama, ps5):
    eng, c = uygulama
    tv_bagla(c)
    assert bekle(lambda: eng.status["state"] == "streaming")
    c.post("/api/stop")
    assert not eng.running() and not cocuklar()
    time.sleep(1.5)  # ~7 yoklama: PS5 hazır, TV bağlı ama askıda
    st = c.get("/api/state").json()
    assert not eng.running() and st["auto"] is False and st["auto_wait"] is None
    n = stream_sayisi(ps5)
    yaz(ps5, "durum", "standby")
    assert bekle(lambda: c.get("/api/state").json()["auto"] is True, 15)  # PS5 kapandı: askı bitti
    time.sleep(0.6)
    assert not eng.running() and stream_sayisi(ps5) == n  # otomatik oturum bekleme modundaki PS5'i uyandırmaz
    assert "wake" not in (ps5 / "cagrilar.log").read_text()
    yaz(ps5, "durum", "ready")
    assert bekle(lambda: eng.status["state"] == "streaming")


def test_tv_gidince_60_sn_sonra_durur(uygulama, ps5, monkeypatch):
    eng, c = uygulama
    ws = tv_bagla(c)
    assert bekle(lambda: eng.status["state"] == "streaming")
    c.acik.remove(ws)
    ws.__exit__(None, None, None)
    assert bekle(lambda: eng.no_tv_since is not None, 10)
    eng.no_tv_since -= 61  # 60 sn beklemek yerine saati ileri al
    assert bekle(lambda: not eng.running(), 15)
    assert eng.status["detail"] == "Otomatik durdu: TV bağlı değil"


def _kos(ps5, stop, statuses):
    gen = source.ps5_frames(Settings(ps5), ps5, stop, lambda s, d: statuses.append((s, d)))
    sayac = [0]

    def run():
        for _ in gen:
            sayac[0] += 1
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th, sayac


def test_kopunca_yeniden_baglanir(ps5):
    yaz(ps5, "sure", "1.5")
    stop, statuses = threading.Event(), []
    th, sayac = _kos(ps5, stop, statuses)
    assert bekle(lambda: sum(s == "streaming" for s, _ in statuses) >= 3, 20), statuses
    assert any(s == "error" and "koptu" in d for s, d in statuses)
    assert sayac[0] > 10 and stream_sayisi(ps5) >= 3
    stop.set()
    th.join(5)
    assert not th.is_alive()


def test_ilk_kare_hemen_gelir_ve_ornekleme_fps(ps5):
    # LOW_PROBE yokken ffmpeg ilk kareyi ~4 sn akış inceledikten sonra veriyordu; fps süzgeci yok, örnekleme _Latest'te
    stop, statuses = threading.Event(), []
    t0 = time.monotonic()
    th, sayac = _kos(ps5, stop, statuses)
    assert bekle(lambda: sayac[0] > 0, 10) and time.monotonic() - t0 < 2.5
    n0 = sayac[0]
    time.sleep(2)
    assert 8 <= sayac[0] - n0 <= 14  # 30 fps akıştan ~source.FPS (6) kare/sn
    stop.set()
    th.join(5)
    assert not th.is_alive()


def test_mesgulken_30_sn_bekler_durdurulunca_hemen_cikar(ps5):
    yaz(ps5, "mesgul", "")
    stop, statuses = threading.Event(), []
    th, _ = _kos(ps5, stop, statuses)
    assert bekle(lambda: ("error", source.BUSY_MSG) in statuses, 10), statuses
    time.sleep(3)
    assert stream_sayisi(ps5) == 1  # 30 sn dolmadan yeniden denemez
    t0 = time.monotonic()
    stop.set()
    th.join(5)
    assert not th.is_alive() and time.monotonic() - t0 < 5


def test_akis_sirasinda_durdurma_sureci_oldurur(ps5):
    stop, statuses = threading.Event(), []
    th, sayac = _kos(ps5, stop, statuses)
    assert bekle(lambda: sayac[0] > 3, 15)
    assert any("ffmpeg" in ad or "sh" in ad for _, _, ad in cocuklar())
    stop.set()
    th.join(5)
    assert not th.is_alive()
    assert not cocuklar()


def _olc():
    gc.collect()
    rss = next(int(x.split()[1]) for x in Path("/proc/self/status").read_text().splitlines() if x.startswith("VmRSS"))
    return {"rss_mb": round(rss / 1024, 1), "is_parcacigi": threading.active_count(),
            "fd": len(os.listdir("/proc/self/fd")), "cocuk": len(cocuklar())}


@pytest.mark.skipif(not os.environ.get("ALTYAZI_UZUN"), reason="uzun: ALTYAZI_UZUN=<dakika> ile çalışır")
def test_uzun_oturum_sizinti_yok(ps5, monkeypatch):
    """ALTYAZI_UZUN dakikalık akış hızlandırılmış, 5 dk'lık parçalar (aralarda kopma + yeniden bağlanma)."""
    dakika = float(os.environ["ALTYAZI_UZUN"])
    parca = min(300.0, dakika * 60)
    yaz(ps5, "sure", str(parca))
    yaz(ps5, "hizli", "")
    gercek = source.ps5_frames

    class Hizli:  # yeniden bağlanma beklemeleri (1..30 sn) ölçümü uzatmasın
        def __init__(self, ev):
            self.ev = ev

        def is_set(self):
            return self.ev.is_set()

        def wait(self, t=None):
            return self.ev.wait(min(t, 0.05) if t else t)
    monkeypatch.setattr(source, "ps5_frames", lambda st, dd, stop, *a, **k: gercek(st, dd, Hizli(stop), *a, **k))
    eng = Engine(ps5, translator_factory=lambda s, c, l: Kimlik(), ocr=SayanOcr(metin=True))
    hedef = int(dakika * 60 * source.FPS * 0.95)  # her parçanın son karesi kaybolabilir
    with TestClient(create_app(eng)) as c:
        c.post("/api/start")
        assert bekle(lambda: eng.ocr.n > 200, 30)
        once = _olc()
        t0 = time.monotonic()
        assert bekle(lambda: eng.ocr.n > hedef - 300, 3600), (stream_sayisi(ps5), eng.ocr.n)
        sonda = _olc()  # son parça akarken (önce ile aynı durum: akış açık)
        assert bekle(lambda: stream_sayisi(ps5) > dakika * 60 / parca, 600), (stream_sayisi(ps5), eng.ocr.n)
        c.post("/api/stop")
        gecen = time.monotonic() - t0
    assert bekle(lambda: not cocuklar(), 15), cocuklar()
    time.sleep(1)  # okuyucu iş parçacıkları EOF'u görsün
    sonra = _olc()
    print(f"\nuzun oturum: {dakika:g} dk akış, {eng.ocr.n} kare, {stream_sayisi(ps5)} bağlantı, "
          f"{gecen:.0f} sn gerçek süre\nönce : {once}\nsonda: {sonda}\nsonra: {sonra}")
    assert eng.ocr.n >= hedef * 0.9
    assert sonra["cocuk"] == 0
    assert sonra["is_parcacigi"] <= once["is_parcacigi"]
    assert sonra["fd"] <= once["fd"]
    assert sonda["is_parcacigi"] <= once["is_parcacigi"] and sonda["fd"] <= once["fd"]
    assert max(sonda["rss_mb"], sonra["rss_mb"]) - once["rss_mb"] < 40


def test_durdur_tv_gider_ps5_kapanip_acilir_tv_gelince_baslar(uygulama, ps5):
    eng, c = uygulama
    ws = tv_bagla(c)
    assert bekle(lambda: eng.status["state"] == "streaming")
    c.post("/api/stop")
    assert eng.auto_suspended
    c.acik.remove(ws)
    ws.__exit__(None, None, None)  # kullanıcı TV'yi kapattı (PS5 TV'siz yoklanmaz: kapanışı görülmez)
    assert bekle(lambda: eng.no_tv_since is not None, 10)
    eng.no_tv_since -= 61
    assert bekle(lambda: not eng.auto_suspended, 10)  # TV 60 sn yok = oturum bitti, askı kalkar
    tv_bagla(c)  # ertesi gün: PS5 zaten 'ready', TV bağlanınca başlar
    assert bekle(lambda: eng.status["state"] == "streaming")
    assert eng.auto_running


def test_elle_oturum_ps5_dinlenmeye_alininca_uyandirmaz(uygulama, ps5):
    eng, c = uygulama
    yaz(ps5, "sure", "1.5")
    c.post("/api/start")  # TV uygulaması olmadan panelden Başlat
    assert bekle(lambda: eng.status["state"] == "streaming")
    yaz(ps5, "durum", "standby")  # kullanıcı PS5'i dinlenme moduna aldı, akış kopar
    assert bekle(lambda: not eng.running(), 10), eng.status
    assert eng.status == {"state": "idle", "detail": "PS5 bekleme modunda"}
    assert "wake" not in (ps5 / "cagrilar.log").read_text()


def _betik(ps5, govde):
    p = ps5 / "ps5grab"
    p.write_text("#!/bin/sh\necho \"$@\" >> \"$SAHTE_PS5/cagrilar.log\"\n"
                 "case \"$1\" in discover) echo '{\"host\":\"h\",\"name\":\"PS5\",\"state\":\"ready\"}';;\n"
                 f"stream) {govde};;\nesac\n")
    p.chmod(0o755)
    return p


def test_donan_akis_yeniden_baglanir(ps5, monkeypatch):
    # CODEC yazıp susan ps5grab (ağ sessizce koptu): bekçi olmadan oturum sonsuza dek 'connecting' kalırdı
    monkeypatch.setenv("PS5GRAB", str(_betik(ps5, 'echo "CODEC h264" >&2; exec sleep 30')))
    monkeypatch.setattr(source, "STALL_S", (0.5, 0.5))
    stop, statuses = threading.Event(), []
    th, _ = _kos(ps5, stop, statuses)
    assert bekle(lambda: stream_sayisi(ps5) >= 2, 10), statuses
    stop.set()
    th.join(5)
    assert not th.is_alive()


def test_ps5grab_hata_nedeni_panele_ulasir(ps5, monkeypatch):
    monkeypatch.setenv("PS5GRAB", str(_betik(ps5, 'echo "HATA: kayit gecersiz, register tekrarlayin" >&2; '
                                                  'echo "baska log" >&2; exit 1')))
    stop, statuses = threading.Event(), []
    th, _ = _kos(ps5, stop, statuses)
    assert bekle(lambda: any(s == "error" for s, _ in statuses), 10)
    stop.set()
    th.join(5)
    assert any(s == "error" and d.startswith("HATA: kayit gecersiz") for s, d in statuses), statuses


def test_ps5_bulunamazsa_hata_sayilmaz(ps5):
    yaz(ps5, "durum", "yok")
    stop, statuses = threading.Event(), []
    th, _ = _kos(ps5, stop, statuses)
    assert bekle(lambda: statuses, 15)
    stop.set()
    th.join(5)
    assert statuses[0][0] == "idle" and "bulunamadı" in statuses[0][1]
