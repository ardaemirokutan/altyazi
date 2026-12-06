# grab/ps5grab

PS5 Remote Play görüntüsünü alıp stdout'a ham H.264 (Annex-B) olarak yazan küçük C programı.
chiaki-ng v1.10.1'in `lib/` kısmını (libchiaki) kullanır. Sözleşme: `../SOZLESME.md` bölüm 1.

## Derleme

```
docker build -t altyazi-grab grab/
```

Builder aşaması chiaki-ng'yi `v1.10.1` etiketinden klonlar (yalnız nanopb, jerasure, gf-complete, curl alt modülleri),
yalnız libchiaki + ps5grab derler. Bağımlılıklar (openssl, json-c, miniupnpc, libevent, opus, curl) statik bağlanır;
binary yalnız glibc ister (`ldd`: libc.so.6). Son aşama `debian:bookworm-slim`, binary `/usr/local/bin/ps5grab`.

Python sunucu imajına almak için (bookworm tabanlı imajlarda ek paket gerekmez):

```
COPY --from=altyazi-grab /usr/local/bin/ps5grab /usr/local/bin/ps5grab
```

Konteyner `--network host` ile çalışmalı (UDP 9302 keşif/uyandırma, TCP 9295 + UDP oturum portları).

## Kayıt (bir kez)

1. PSN Account-ID (8 bayt, base64, ör. `AbCdEfGhIjk=`) bul. Yollar:
   - PC'deki chiaki-ng: kayıt ekranında "PSN Login" ya da "Public Lookup" düğmesi bunu doldurur
     (chiaki-ng docs/setup/configuration.md). PC'de zaten kayıtlı chiaki-ng varsa ayarlarında aynı değer durur.
   - chiaki-ng deposundaki `scripts/psn-account-id.py` (PSN girişi ile).
2. PS5: Ayarlar > Sistem > Uzaktan Oynatma > Cihazı Bağla. Ekranda 8 haneli PIN çıkar (kısa süre geçerli).
3. Sunucuda (PIN ekranı açıkken):

```
docker run --rm --network host -v ~/projeler/altyazi/data:/data altyazi-grab \
  ps5grab register --host 192.168.1.54 --account-id 'AbCdEfGhIjk=' --pin 12345678 --out /data/regist.json
```

`data/regist.json` (izin 600) şunları içerir: host, nickname, mac, regist_key, rp_key, rp_key_type.
Bu dosya sırdır; git'e girmez (`data/` .gitignore'da).

## Komutlar

```
ps5grab discover [--host IP] [--timeout SN]     # satır başına {"host","name","state":"ready|standby"}
ps5grab wake   --host IP --regist /data/regist.json
ps5grab stream --host IP --regist /data/regist.json [--res 720|1080] [--fps 30|60] > video.h264
ps5grab -v <komut> ...                          # ayrıntılı libchiaki logu (stderr)
```

- `--host` verilmezse wake/stream kayıt dosyasındaki host'u kullanır.
- stream: stderr'in ilk satırı `CODEC h264`; ses atılır, kumanda girdisi gönderilmez. Varsayılan 720p 30fps
  (chiaki preseti, 10 Mbps). Kopmada çıkış kodu 1, Ctrl+C/SIGTERM ile durdurulunca 0.
- Örnek boru: `ps5grab stream --regist /data/regist.json | ffmpeg -f h264 -i - -vf fps=4 ...`

Çıkış kodları: 0 başarı, 1 bağlantı/oturum hatası, 2 yanlış argüman ya da kayıt dosyası yok/bozuk.

## Bilinen durumlar

- PS5 tek Remote Play oturumu kabul eder. PC'de CouchSubs/chiaki bağlıyken stream şunu der:
  `Remote Play on Console is already in use. PS5 baska bir Remote Play istemcisine bagli ...`
- PS5 Wi-Fi'deyse yayın (broadcast) keşfi bazen cevapsız kalır; `discover --host <IP>` daha güvenilir.
- PS5'te Remote Play giriş PIN'i açıksa stream desteklemez ve hata verir.
