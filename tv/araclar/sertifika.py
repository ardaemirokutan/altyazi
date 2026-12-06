#!/usr/bin/env python3
"""Samsung TV icin author + distributor sertifikasi uretir (Tizen Studio Sertifika Yoneticisi'nin isi).

Akis ve uc noktalar AeroTizen cli/src/aerotizen/certs.py'den (MIT, (c) 2026 Hamza El Alaoui) alindi.
Samsung girisi kullanicinin tarayicisinda yapilir; bu arac sifreye hic dokunmaz.
PC'den (sertifika.py basladiktan sonra):  ssh -L 4794:127.0.0.1:4794 user@192.168.1.56   (PC'nin localhost:4794'u bu dinleyiciye gelir)
Kullanim: sertifika.py <DUID> [--kuru] [--cikti DIZIN]
"""
import argparse, http.server, json, os, secrets, threading, urllib.error, urllib.parse, urllib.request, uuid
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.expanduser("~/projeler/altyazi/data/tizen-sert")
GATE = "https://account.samsung.com/accounts/be1dce529476c1a6d407c4c7578c31bd/signInGate"
CLIENT_ID, PORT, PATH = "v285zxnl3h", 4794, "/signin/callback"
CA = "https://svdca.samsungqbe.com/apis"
TIMEOUT = 300


def giris_url(state):
    redirect = urllib.parse.quote(f"http://localhost:{PORT}{PATH}", safe="")
    return f"{GATE}?locale=&clientId={CLIENT_ID}&redirect_uri={redirect}&state={state}&tokenType=TOKEN"


def dinle(state):
    """127.0.0.1:4794'te callback POST'unu bekleyen sunucu ve sonucu tutan dict dondurur."""
    sonuc = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            ok = False
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if self.path == PATH and 0 < n <= 65536:
                    form = urllib.parse.parse_qs(self.rfile.read(n).decode())
                    auth = json.loads(form["code"][0])
                    ok = secrets.compare_digest(form.get("state", [""])[0], state) and all(
                        isinstance(auth.get(k), str) and auth[k].strip() for k in ("access_token", "userId"))
                    if ok:
                        sonuc.update(auth)
            except (OSError, ValueError, KeyError, TypeError):
                pass
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Giris tamam, sekmeyi kapatabilirsin." if ok else b"Giris basarisiz.")

        def log_message(self, *a):
            pass

    return http.server.HTTPServer(("127.0.0.1", PORT), H), sonuc


def csr(key, subject, sans=()):
    b = x509.CertificateSigningRequestBuilder().subject_name(x509.Name(subject))
    if sans:
        b = b.add_extension(x509.SubjectAlternativeName([x509.UniformResourceIdentifier(u) for u in sans]), False)
    return b.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


def gonder(yol, alanlar, dosya, veri):
    sinir = uuid.uuid4().hex
    gov = b"".join(f'--{sinir}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                   for k, v in alanlar.items())
    gov += (f'--{sinir}\r\nContent-Disposition: form-data; name="csr"; filename="{dosya}"\r\n'
            f'Content-Type: application/octet-stream\r\n\r\n').encode() + veri + f"\r\n--{sinir}--\r\n".encode()
    r = urllib.request.Request(f"{CA}/{yol}", gov, {"Content-Type": f"multipart/form-data; boundary={sinir}"})
    try:
        return urllib.request.urlopen(r, timeout=60).read()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Samsung {yol} reddetti: {e.code} {e.read().decode(errors='replace')[:300]}")


def cert(veri):
    try:
        return x509.load_pem_x509_certificate(veri)
    except ValueError:
        return x509.load_der_x509_certificate(veri)


def yaz(yol, veri):
    with open(os.open(yol, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(veri)


def uret(duid, auth, cikti):
    token, email = auth["access_token"], auth.get("inputEmailID") or ""
    sifre = secrets.token_urlsafe(18)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    a_csr = csr(key, [x509.NameAttribute(NameOID.COMMON_NAME, "altyazi")])
    d_csr = csr(key, [x509.NameAttribute(NameOID.COMMON_NAME, "TizenSDK"),
                      x509.NameAttribute(NameOID.EMAIL_ADDRESS, email)],
                ["URN:tizen:packageid=", f"URN:tizen:deviceid={duid}"])
    ortak = {"access_token": token, "user_id": auth["userId"], "platform": "VD"}
    dist = dict(ortak, privilege_level="public", developer_type="Individual")
    author = cert(gonder("v3/authors", ortak, "author.csr", a_csr))
    profil = gonder("v1/distributors", dist, "distributor.csr", d_csr)
    distributor = cert(gonder("v3/distributors", dist, "distributor.csr", d_csr))
    os.makedirs(cikti, mode=0o700, exist_ok=True)
    os.chmod(cikti, 0o700)
    for ad, c, ca in (("author", author, "vd_tizen_dev_author_ca.cer"), ("distributor", distributor, "vd_tizen_dev_public2.crt")):
        with open(os.path.join(HERE, "ca", ca), "rb") as f:
            zincir = [cert(f.read())]
        yaz(os.path.join(cikti, f"{ad}.p12"), pkcs12.serialize_key_and_certificates(
            ad.encode(), key, c, zincir, serialization.BestAvailableEncryption(sifre.encode())))
    yaz(os.path.join(cikti, "password.txt"), sifre.encode())
    yaz(os.path.join(cikti, "device-profile.xml"), profil)  # kurulumda TV'ye itilir


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("duid")
    p.add_argument("--kuru", action="store_true", help="dinleyiciyi ac, sahte callback ile dene, Samsung'a istek atma")
    p.add_argument("--cikti", default=OUT)
    a = p.parse_args()
    state = secrets.token_urlsafe(32)
    srv, sonuc = dinle(state)
    print("Dinleyici acik: 127.0.0.1:%d\nTarayicida (PC'de) ac:\n  %s" % (PORT, giris_url(state)))
    if a.kuru:
        thr = threading.Thread(target=srv.handle_request)
        thr.start()
        body = urllib.parse.urlencode({"state": state, "code": json.dumps({"access_token": "x", "userId": "x"})}).encode()
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}{PATH}", body, timeout=5).read()
        thr.join()
        print("kuru: sahte callback alindi =", bool(sonuc), "(Samsung'a istek atilmadi)")
        return
    srv.timeout = 1
    for _ in range(TIMEOUT):
        srv.handle_request()
        if sonuc:
            break
    srv.server_close()
    if not sonuc:
        raise SystemExit("Giris tamamlanmadi (zaman asimi).")
    print("Giris alindi, sertifikalar isteniyor...")
    uret(a.duid, sonuc, a.cikti)
    print("Yazildi:", a.cikti)


if __name__ == "__main__":
    main()
