#!/bin/sh
# Sahte ps5grab (SOZLESME.md 1): gerçek PS5'e gitmeden ps5 kaynağını uçtan uca sınamak için.
# Davranış $SAHTE_PS5 dizinindeki dosyalarla ayarlanır (test çalışırken değiştirilebilir):
#   durum   ready | standby | yok   (discover sonucu; yok = konsol bulunamadı)
#   mesgul  varsa stream "already in use" ile çıkar
#   sure    stream kaç sn video bassın, sonra kopsun (varsayılan 3600)
#   hizli   varsa video gerçek zamanlı değil, olabildiğince hızlı basılır (uzun oturum ölçümü)
#   video   varsa bu dosya oynatılır, yoksa ffmpeg testsrc2
# Her çağrı $SAHTE_PS5/cagrilar.log'a yazılır.
d="${SAHTE_PS5:?SAHTE_PS5 dizini verilmeli}"
echo "$@" >> "$d/cagrilar.log"
case "$1" in
  discover)
    st=$(cat "$d/durum" 2>/dev/null || echo ready)
    [ "$st" = yok ] || echo '{"host":"192.168.1.54","name":"PS5","state":"'"$st"'"}' ;;
  wake) echo ready > "$d/durum" ;;
  stream)
    if [ -f "$d/mesgul" ]; then echo "Session error: Remote Play already in use" >&2; exit 1; fi
    echo "CODEC h264" >&2
    sure=$(cat "$d/sure" 2>/dev/null || echo 3600)
    re=-re; [ -f "$d/hizli" ] && re=
    if [ -f "$d/video" ]; then src="-i $(cat "$d/video")"; else src="-f lavfi -i testsrc2=size=320x180:rate=30"; fi
    # exec: ps5grab öldürülünce ffmpeg yetim kalmasın (gerçek ps5grab tek süreç); kopma = ffmpeg -t sonu
    exec ffmpeg -loglevel error $re $src -t "$sure" -an -c:v libx264 -preset ultrafast -tune zerolatency -f h264 - ;;
  *) echo "bilinmeyen komut: $1" >&2; exit 2 ;;
esac
