# Altyazı

**EN:** Live Turkish subtitles for PS5 games on a Samsung Tizen TV. The PS5 is read over Remote Play (via chiaki-ng's libchiaki), each frame goes through OCR (RapidOCR), the text is translated (Claude API, optional local opus-mt fallback) and sent over WebSocket to a Tizen web app on the TV and to a phone control panel.
Unofficial hobby project, not affiliated with or endorsed by Sony or Samsung.

- Requirements: a PS5 registered for Remote Play, a Samsung Tizen TV in developer mode (HDMI passthrough from a capture setup), a Linux host with Docker, an Anthropic API key (entered in the panel).
- Install: `docker compose up -d --build`, then open `http://<host>:8090` and set the PS5 IP and API key in the panel. See `KULLANIM.md` (Turkish) and `grab/README.md` (PS5 registration).
- Local opus-mt model is not in the repo; `server/indir_yerel_model.sh` downloads and converts it.
- Tests: `cd server && python -m pytest -q`.

**TR:** PS5 oyun altyazısını OCR ile okuyup Türkçeye çevirir; Samsung Tizen TV'de ve telefon panelinde gösterir. Sony/Samsung ile bağlantısı yoktur. Kurulum: `docker compose up -d --build`, sonra `http://<sunucu>:8090` panelinde PS5 IP'si ve API anahtarı girilir. Ayrıntı: `KULLANIM.md`.

## License / Third party
AGPL-3.0 (see `LICENSE`), because `grab/` links libchiaki from [chiaki-ng](https://github.com/streetpea/chiaki-ng) (AGPL-3.0-only-OpenSSL). Also: AeroTizen (MIT, `tv/araclar/LICENSE-AeroTizen`), [RapidOCR](https://github.com/RapidAI/RapidOCR), Helsinki-NLP opus-mt (downloaded, not included), Atkinson Hyperlegible and Barlow fonts (OFL, `tv/fonts/`).

---

# Altyazı

Genel bilgi: SOZLESME.md (bileşenler arası sözleşme).

## İzleme ve bildirim

### Sağlık ucu
`GET http://localhost:8090/api/health` döndürür: `ok`, `state`, `error_for_s` (kesintisiz hata süresi), `errors` (açılıştan beri hata sayısı), `ocr_loaded`, `last_frame_age_s`, `translator_ready`.
5 dakikadan uzun süren hatada (ör. PS5 "already in use", OCR hatası) HTTP 503 döner; diğer durumlarda 200 (PS5 kapalı/boşta olması hata sayılmaz).

### Uptime Kuma'ya ekleme (elle, panelden)
1. http://localhost:3001 > Yeni İzleyici.
2. Tür: HTTP(s). Ad: Altyazı. URL: `http://192.168.1.56:8090/api/health` (Kuma konteynerinden host ağına; gerekirse ufw 172.16/12 kuralı zaten var).
3. Aralık 60 sn, yeniden deneme 2. Bildirim: mevcut ntfy bildirimini seç.
Kuma 503'ü "düştü" sayar; konteyner kapalıysa bağlantı hatası da düştü sayılır.

### ntfy bildirimleri
Panel ayarları (`PUT /api/settings`): `"notify": {"enabled": true, "topic": "sunucu", "cost_limit_usd": 5}`. Varsayılan kapalı.
Olaylar: PS5 oturumu başladı (10 dk'da en çok bir), 5 dk'dan uzun hata (saatte bir), Claude anahtarı reddedildi / 401 (saatte bir), aylık tahmini maliyet `cost_limit_usd`'yi geçti (ayda bir; 0 = kapalı).

Yayın token'ı koda yazılmaz; konteyner `data/ntfy-token` dosyasından okur (yol `NTFY_TOKEN_FILE` ile değişir, sunucu adresi `NTFY_URL`, varsayılan `http://127.0.0.1:2586`):

    install -m 600 ~/projeler/ntfy/.yayin-token ~/projeler/altyazi/data/ntfy-token

### Maliyet sayacı
Her Claude yanıtının usage token sayısı toplanır (claude-haiku-5-5: girdi $0.10/MTok, çıktı $0.50/MTok; önbellek yazma 1.25x, okuma 0.1x girdi). `data/cost.json` günlük tutar; `/api/state` içinde `cost_today_usd` ve `cost_month_usd`. Tahmindir, fatura değildir.
