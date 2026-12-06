# TV kurulumu (Tizen Studio'suz)

Araclar saf Python: `sdb.py` (TV ile sdb protokolu) ve `signer.py` (.wgt imzasi) AeroTizen'den alindi (MIT, `LICENSE-AeroTizen`), `ca/` Samsung genel CA sertifikalari. Docker gerekmez. Bagimlilik: `cryptography` (kur.sh `.venv` icine kurar).

## Senin yapacaklarin
1. TV'de Uygulamalar -> kumandadan `12345` -> Gelistirici modu ON, Host IP = `192.168.1.56` (sunucu), TV'yi yeniden baslat.
2. Sunucuda DUID'i oku (sertifika bu TV'ye baglanir): `.venv/bin/python tv.py duid`
3. Sertifika (bir kez). Sunucuda: `.venv/bin/python sertifika.py <DUID>` (giris URL'sini yazar, bekler).
   PC'den (baska pencere): `ssh -L 4794:127.0.0.1:4794 user@192.168.1.56`
   PC tarayicisinda yazdirilan URL'yi ac, Samsung hesabinla gir (sifreyi sadece sen yazarsin). "Giris tamam" gorununce sunucu .p12 dosyalarini `data/tizen-sert/` altina yazar.
4. Kur: `./kur.sh` (paketle + imzala + kur + baslat). TV IP degisirse `./kur.sh <IP>`.

Deneme (Samsung'a istek atmaz): `.venv/bin/python sertifika.py <DUID> --kuru`

## Notlar
- Pakete `dev/`, `araclar/`, `build.md` girmez; `icon.png` yoksa gecici bir yer tutucu eklenir.
- Gercek TV'de kurulum, sertifika ve imza dogrulamasi henuz denenmedi (sertifika bekleniyor).
