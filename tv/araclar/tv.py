#!/usr/bin/env python3
"""TV'ye kurulum: duid | paketle | kur | calistir. sdb + imza saf Python (Tizen Studio gerekmez)."""
import argparse, os, re, shutil, struct, sys, tempfile, zlib
import sdb, signer

TV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERT = os.path.expanduser("~/projeler/altyazi/data/tizen-sert")
HARIC = {"dev", "araclar", "build.md"}  # pakete girmez


def ayar():
    xml = open(os.path.join(TV, "config.xml"), encoding="utf-8").read()
    return re.search(r'<tizen:application id="([^"]+)"', xml).group(1)


def png(boyut=117):  # config.xml icon.png ister; yoksa duz renkli yer tutucu
    ham = b"".join(b"\0" + b"\x22\x55\xaa" * boyut for _ in range(boyut))
    parca = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + parca(b"IHDR", struct.pack(">IIBBBBB", boyut, boyut, 8, 2, 0, 0, 0))
            + parca(b"IDAT", zlib.compress(ham)) + parca(b"IEND", b""))


def paketle(sert, cikti):
    gecici = tempfile.mkdtemp()
    try:
        src = os.path.join(gecici, "src")
        shutil.copytree(TV, src, ignore=lambda d, n: [x for x in n if (d == TV and x in HARIC) or x.startswith(".")])
        if not os.path.exists(os.path.join(src, "icon.png")):
            open(os.path.join(src, "icon.png"), "wb").write(png())
        signer.sign_wgt(src, cikti, sert)
    finally:
        shutil.rmtree(gecici)
    return cikti


def main():
    p = argparse.ArgumentParser()
    p.add_argument("komut", choices=["duid", "paketle", "kur", "calistir"])
    p.add_argument("--tv", default="192.168.1.58")
    p.add_argument("--sert", default=SERT)
    p.add_argument("--cikti", default=os.path.join(tempfile.gettempdir(), "Altyazi.wgt"))
    a = p.parse_args()
    if a.komut == "paketle":
        print("Yazildi:", paketle(a.sert, a.cikti))
        return
    app_id = ayar()
    with sdb.Sdb(a.tv) as tv:
        if a.komut == "duid":
            print(tv.duid())
        elif a.komut == "kur":
            wgt = paketle(a.sert, a.cikti)
            yol = tv.capability().get("sdk_toolpath", "/home/owner/share/tmp/sdk_tools").rstrip("/")
            if not re.fullmatch(r"(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)+", yol):
                sys.exit("TV gecersiz sdk_toolpath bildirdi")
            tv.push(open(os.path.join(a.sert, "device-profile.xml"), "rb").read(), f"{yol}/device-profile.xml")
            cevap = tv.install(app_id, open(wgt, "rb").read(), yol)
            print(cevap.strip())
            if not re.search(rf"app_id\[{re.escape(app_id)}\]\s+install completed", cevap, re.I):
                sys.exit("TV kurulumu onaylamadi")
        else:
            print(tv.launch(app_id).strip())


if __name__ == "__main__":
    main()
