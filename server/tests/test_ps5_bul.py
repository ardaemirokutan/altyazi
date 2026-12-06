"""PS5 IP'si değişince unicast tarama: soket sahte, gerçek ağa paket gitmez."""
import json

import source


class FakeSock:
    def __init__(self, reply_ip, host_id):
        self.reply = (f"HTTP/1.1 620 Server Standby\nhost-id:{host_id}\nhost-type:PS5\n".encode(), (reply_ip, 9302))
        self.sent, self.given = [], False

    def settimeout(self, t): pass
    def close(self): pass
    def sendto(self, data, addr): self.sent.append(addr)

    def recvfrom(self, n):
        if self.given:
            raise TimeoutError
        self.given = True
        return self.reply


def test_scan_mac_eslesirse_ip_doner(monkeypatch):
    fs = FakeSock("192.168.1.59", "020000000001")
    monkeypatch.setattr(source.socket, "socket", lambda *a: fs)
    assert source.scan_subnet("192.168.1.54", "02:00:00:00:00:01") == "192.168.1.59"
    assert len(fs.sent) == 254 and fs.sent[0] == ("192.168.1.1", 9302)


def test_scan_baska_ps5e_gecilmez(monkeypatch):
    monkeypatch.setattr(source.socket, "socket", lambda *a: FakeSock("192.168.1.77", "AAAAAAAAAAAA"))
    assert source.scan_subnet("192.168.1.54", "02:00:00:00:00:01", wait=0.05) is None


def test_relocate_ayari_gunceller_ve_2dk_sinirlar(tmp_path, monkeypatch):
    (tmp_path / "regist.json").write_text(json.dumps({"mac": "02:00:00:00:00:01"}))

    class S(dict):
        def update(self, b): self["ps5"] = {**self["ps5"], **b["ps5"]}
    s, msgs, scans = S(ps5={"host": "192.168.1.54"}), [], []
    monkeypatch.setattr(source, "_scan_at", float("-inf"))
    monkeypatch.setattr(source, "scan_subnet", lambda h, m: scans.append(m) or "192.168.1.59")
    assert source._relocate(s, tmp_path / "regist.json", lambda a, b: msgs.append(b)) == "192.168.1.59"
    assert s["ps5"]["host"] == "192.168.1.59" and "yeni adreste bulundu: 192.168.1.59" in msgs[0]
    assert source._relocate(s, tmp_path / "regist.json", lambda a, b: None) is None and len(scans) == 1  # 2 dk içinde tekrar yok


def test_scan_yanlis_port_ya_da_dis_ip_ya_da_ps5_degil_reddedilir(monkeypatch):
    for ip, port, htype in [("192.168.1.59", 4444, "PS5"), ("10.0.0.5", 9302, "PS5"), ("192.168.1.59", 9302, "PS4")]:
        fs = FakeSock(ip, "020000000001")
        fs.reply = (f"HTTP/1.1 620\nhost-id:020000000001\nhost-type:{htype}\n".encode(), (ip, port))
        monkeypatch.setattr(source.socket, "socket", lambda *a, fs=fs: fs)
        assert source.scan_subnet("192.168.1.54", "02:00:00:00:00:01", wait=0.05) is None
