#!/bin/bash
# Tek komut: paketle, imzala, kur, baslat.  Kullanim: kur.sh [TV_IP]
set -euo pipefail
cd "$(dirname "$0")"
TV=${1:-192.168.1.58}
[ -x .venv/bin/python ] || { python3 -m venv .venv && .venv/bin/pip -q install cryptography; }
[ -f ~/projeler/altyazi/data/tizen-sert/distributor.p12 ] || {
  echo "Sertifika yok. Once: .venv/bin/python sertifika.py \$(.venv/bin/python tv.py duid --tv $TV)  (README.md)"; exit 1; }
.venv/bin/python tv.py kur --tv "$TV"
.venv/bin/python tv.py calistir --tv "$TV"
