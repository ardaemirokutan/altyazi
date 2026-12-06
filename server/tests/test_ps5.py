"""ps5grab yerine sahte betik: discover/wake/stream/register akışı (gerçek PS5'e gidilmez)."""
import threading

import pytest

import source
from settings import Settings

FAKE = r"""#!/bin/sh
echo "$@" >> "{log}"
case "$1" in
  discover) if [ -f "{d}/awake" ]; then st=ready; else st=standby; fi
            echo '{{"host":"192.168.1.54","name":"PS5","state":"'$st'"}}' ;;
  wake) touch "{d}/awake" ;;
  stream) echo "Session error: Remote Play already in use" >&2; exit 1 ;;
  register) for a; do case "$prev" in --out) echo '{{"regist_key":"x"}}' > "$a";; esac; prev="$a"; done ;;
esac
"""


@pytest.fixture
def fake_grab(tmp_path, monkeypatch):
    p = tmp_path / "ps5grab"
    p.write_text(FAKE.format(log=tmp_path / "calls.log", d=tmp_path))
    p.chmod(0o755)
    monkeypatch.setenv("PS5GRAB", str(p))
    (tmp_path / "regist.json").write_text("{}")
    return tmp_path


def test_standby_uyandirir_mesgulse_turkce_mesaj_ve_30sn(fake_grab, monkeypatch):
    statuses, waits = [], []
    stop = threading.Event()

    def fake_wait(t=None):
        waits.append(t)
        if len(waits) > 3:
            threading.Event.set(stop)
        return stop.is_set()
    monkeypatch.setattr(stop, "wait", fake_wait)
    gen = source.ps5_frames(Settings(fake_grab), fake_grab, stop, lambda s, d: statuses.append((s, d)))

    def run():
        for _ in gen:
            pass
    th = threading.Thread(target=run)
    th.start()
    th.join(30)
    stop.set()
    calls = (fake_grab / "calls.log").read_text()
    assert "discover --timeout 2 --host 192.168.1.54" in calls and "wake --host 192.168.1.54" in calls
    assert ("error", source.BUSY_MSG) in statuses
    assert 30 in waits  # meşgulken sık deneme yok


def test_register_ve_discover_ucu(fake_grab):
    from fastapi.testclient import TestClient
    from main import Engine, create_app
    eng = Engine(fake_grab, ocr=object())
    (fake_grab / "regist.json").unlink()
    with TestClient(create_app(eng)) as c:
        assert c.get("/api/ps5/discover").json()["consoles"][0]["state"] == "standby"
        assert c.post("/api/ps5/register", json={"pin": "123", "account_id": "abc="}).status_code == 400
        r = c.post("/api/ps5/register", json={"pin": "12345678", "account_id": "AAAAAAAAAAA="})
        assert r.json() == {"ok": True}
    assert (fake_grab / "regist.json").exists()
    assert oct((fake_grab / "regist.json").stat().st_mode)[-3:] == "600"


def test_register_hata_ayrintisi_sizmaz(tmp_path, monkeypatch):
    import main
    from fastapi.testclient import TestClient
    p = tmp_path / "ps5grab"
    p.write_text('#!/bin/sh\necho "regist_key=GIZLI123 ham log" >&2\nexit 1\n')
    p.chmod(0o755)
    monkeypatch.setenv("PS5GRAB", str(p))
    app = main.create_app(main.Engine(tmp_path))
    app.state.engine.settings["ps5"]["host"] = "192.168.1.54"
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        r = c.post("/api/ps5/register", json={"pin": "12345678", "account_id": "AAAAAAAAAAA="})
        assert r.status_code == 502 and "GIZLI123" not in r.text
        p.write_text('#!/bin/sh\necho "Kayit basarisiz: PIN yanlis." >&2\nexit 1\n')
        r = c.post("/api/ps5/register", json={"pin": "12345678", "account_id": "AAAAAAAAAAA="})
        assert "Kayit basarisiz: PIN yanlis" in r.text
