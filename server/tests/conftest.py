import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))


@pytest.fixture(scope="session")
def history():
    srcs = ["E07\nHe did us a solid then.", "Hello?", "Meet me at the docks.", "Take the next right.",
            "each", "Oynavan Arkadaslar", "Rescue Lori"]  # sentetik geçmiş kayıtları
    return [{"source": s} for s in srcs]


def subtitle_frame(lines, size=30):
    """1280x720 BGR kare; altyazı CouchSubs GTA 6 bölgesinin (top .72) içinde, beyaz yazı + gölge."""
    img = Image.new("RGB", (1280, 720), (52, 78, 41))
    d = ImageDraw.Draw(img)
    for x in range(0, 1280, 40):  # düz olmayan arka plan
        d.line([(x, 0), (x + 200, 720)], fill=(70, 95, 60), width=6)
    f = ImageFont.load_default(size=size)
    for i, ln in enumerate(lines):
        w = d.textlength(ln, font=f)
        # alta çapalı (gerçek altyazı gibi; sözleşme v5: öğrenme yokken bölgenin alt %45i kuralı)
        x, y = (1280 - w) / 2, 640 - (len(lines) - 1 - i) * (size + 10)
        d.text((x + 2, y + 2), ln, font=f, fill=(0, 0, 0))
        d.text((x, y), ln, font=f, fill=(255, 255, 255))
    return np.array(img)[:, :, ::-1].copy()


class FakeClient:
    """anthropic.AsyncAnthropic yerine: messages.create çağrılarını kaydeder."""

    def __init__(self, reply="Çeviri", exc=None):
        self.calls, self.reply, self.exc = [], reply, exc
        self.messages = SimpleNamespace(create=self.create)

    async def create(self, **kw):
        self.calls.append(kw)
        if self.exc:
            raise self.exc
        text = self.reply(kw) if callable(self.reply) else self.reply
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])


@pytest.fixture(autouse=True)
def _test_host(monkeypatch):
    monkeypatch.setenv("ALTYAZI_HOSTS", "testserver")  # TestClient'ın Host'u


@pytest.fixture(autouse=True)
def _test_client_trusted(monkeypatch):
    import main  # TestClient'ın varsayılan adresi "testclient": eski testler yerel (127.0.0.1) istemci sayılır
    monkeypatch.setattr(main, "TRUSTED_IPS", main.TRUSTED_IPS | {"testclient"})


@pytest.fixture(autouse=True)
def _ornek_ag_varsayilanlari(monkeypatch):
    import settings  # üretim varsayılanı boş (kullanıcı panelde girer); testler örnek ev ağı adreslerini varsayar
    monkeypatch.setitem(settings.DEFAULTS["ps5"], "host", "192.168.1.54")
    monkeypatch.setitem(settings.DEFAULTS, "tv_host", "192.168.1.58")
