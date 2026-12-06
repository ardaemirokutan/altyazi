#!/bin/sh
# İsteğe bağlı: yerel yedek çeviri modeli (Helsinki-NLP/opus-mt-tc-big-en-tr -> CTranslate2).
# Dönüştürme için geçici olarak transformers + torch gerekir (~2 GB indirme); sonuç data/models/ altına yazılır.
# Kullanım (server/ içinde): sh indir_yerel_model.sh   | Docker: docker exec <konteyner> sh indir_yerel_model.sh
set -e
OUT="${ALTYAZI_DATA:-$(dirname "$0")/data}/models/opus-mt-en-tr"
VENV=$(mktemp -d)
python3 -m venv "$VENV"
"$VENV/bin/pip" install -q ctranslate2 transformers sentencepiece torch --extra-index-url https://download.pytorch.org/whl/cpu
"$VENV/bin/ct2-transformers-converter" --model Helsinki-NLP/opus-mt-tc-big-en-tr --output_dir "$OUT" \
  --copy_files source.spm target.spm --quantization int8 --force
rm -rf "$VENV"
echo "Hazır: $OUT (sunucuyu yeniden başlatınca yerel motor açılır)"
