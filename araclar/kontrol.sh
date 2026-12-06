#!/usr/bin/env bash
# Canlı kurulum sağlık kontrolü: yalnız OKUR (GET, ping, port, docker inspect). Kullanım: araclar/kontrol.sh [--test]
set -u
KOK="$(cd "$(dirname "$0")/.." && pwd)"
API=http://127.0.0.1:8090
TV="${TV_IP:-192.168.1.58}"
HATA=0; UYARI=0
say() { printf '%s: %s\n' "$1" "$2"; case $1 in HATA) HATA=$((HATA+1));; UYARI) UYARI=$((UYARI+1));; esac; }
jq_() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get(sys.argv[1],""))' "$1" 2>/dev/null; }

# 1. Konteyner + imaj yaşı
if [ "$(docker inspect -f '{{.State.Running}}' altyazi 2>/dev/null)" = true ]; then
  say TAMAM "konteyner altyazi çalışıyor"
  img=$(docker inspect -f '{{.Image}}' altyazi); olus=$(docker inspect -f '{{.Created}}' "$img" 2>/dev/null)
  imt=$(date -d "$olus" +%s 2>/dev/null || echo 0); cmt=$(git -C "$KOK" log -1 --format=%ct 2>/dev/null || echo 0)
  if [ "$imt" -ge "$cmt" ]; then say TAMAM "imaj son commit'ten yeni"
  else say UYARI "eski imaj: son commit imajdan yeni, 'docker compose up -d --build' gerekebilir"; fi
else say HATA "konteyner altyazi çalışmıyor"; fi

# 2. health + state
if h=$(curl -fsS -m 5 $API/api/health 2>/dev/null); then say TAMAM "/api/health ok=$(echo "$h" | jq_ ok)"
else say HATA "/api/health yanıt vermiyor ya da ok değil"; fi
tvc=""
if st=$(curl -fsS -m 5 $API/api/state 2>/dev/null); then
  say TAMAM "durum: state=$(echo "$st" | jq_ state) source=$(echo "$st" | jq_ source) engine_ready=$(echo "$st" | jq_ engine_ready)"
  [ "$(echo "$st" | jq_ engine_ready)" = True ] || say UYARI "çeviri motoru hazır değil: API anahtarını kontrol et"
  tvc=$(echo "$st" | jq_ tv_clients)
else say HATA "/api/state yanıt vermiyor"; fi

# 3. şifre
case $(curl -fsS -m 5 $API/api/auth 2>/dev/null | jq_ set) in
  True) say TAMAM "panel şifresi kurulu";;
  False) say UYARI "panelde şifre belirle";;
  *) say HATA "/api/auth okunamadı";;
esac

# 4. TV
if ping -c1 -W2 "$TV" >/dev/null 2>&1; then
  say TAMAM "TV $TV ping yanıt veriyor"
  if timeout 3 bash -c "echo >/dev/tcp/$TV/26101" 2>/dev/null; then say TAMAM "TV sdb portu 26101 açık"
  else say UYARI "TV sdb portu 26101 kapalı (geliştirici modu kapalı olabilir)"; fi
else say UYARI "TV $TV kapalı ya da ağda değil"; fi
if [ -n "$tvc" ]; then
  if [ "$tvc" -gt 0 ] 2>/dev/null; then say TAMAM "sunucuya bağlı TV istemcisi: $tvc"
  else say UYARI "sunucuya bağlı TV istemcisi yok"; fi
fi

# 5. PS5 (ayar okunur, değiştirilmez)
ps=$(curl -fsS -m 5 $API/api/settings 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["ps5"]["host"])' 2>/dev/null)
if [ -z "$ps" ]; then say HATA "ayardan PS5 adresi okunamadı"
elif ping -c1 -W2 "$ps" >/dev/null 2>&1; then say TAMAM "PS5 $ps ping yanıt veriyor"
else
  say UYARI "PS5 $ps yanıt vermiyor (kapalı ya da dinlenmede)"
  yeni=$(docker exec -e PS5="$ps" altyazi python -c '
import json, os, source
try: print(source.scan_subnet(os.environ["PS5"], json.load(open("data/regist.json")).get("mac", "")) or "")
except Exception: pass' 2>/dev/null)
  if [ -n "$yeni" ]; then say UYARI "PS5 ağda $yeni adresinde bulundu (ayar değiştirilmedi)"
  else say UYARI "PS5 /24 taramasında da bulunamadı"; fi
fi

# 6. Cloudflare Access
cf=$(curl -sS -m 8 -o /dev/null -w '%{http_code} %{redirect_url}' https://altyazi.example.com 2>/dev/null)
case $cf in
  302*cloudflareaccess*) say TAMAM "altyazi.example.com Cloudflare Access'e yönlendiriyor";;
  "") say UYARI "altyazi.example.com'e ulaşılamadı";;
  *) say HATA "altyazi.example.com Access'e yönlendirmiyor (HTTP ${cf%% *}): herkese açık olabilir";;
esac

# 7. testler (isteğe bağlı)
if [ "${1:-}" = --test ]; then
  if docker run --rm -v "$KOK/server:/app" altyazi-test python -m pytest -q >/dev/null 2>&1; then say TAMAM "pytest geçti"; else say HATA "pytest başarısız"; fi
  if (cd "$KOK/tv" && node --test test >/dev/null 2>&1); then say TAMAM "node --test geçti"; else say HATA "node --test başarısız"; fi
  if (cd "$KOK" && node tv/test/senaryo.mjs >/dev/null 2>&1); then say TAMAM "senaryo.mjs geçti"; else say HATA "senaryo.mjs başarısız"; fi
fi

echo "ÖZET: $HATA hata, $UYARI uyarı"
[ "$HATA" -eq 0 ]
