#!/bin/sh
# 로컬 음성 엔진 설치: 사용자 폴더에만 설치한다(시스템 패키지·sudo 불필요).
#   venv  : ${GHELL_VENV:-~/.local/share/ghell/venv}   (sherpa-onnx, numpy)
#   모델  : ${GHELL_MODELS:-~/.local/share/ghell/models} (약 210MB)
#     - 인식: sherpa-onnx-zipformer-korean-2024-06-24 (int8 파일만 남김)
#     - 합성: sherpa-onnx-supertonic-3-tts-int8-2026-05-11
set -eu
VENV="${GHELL_VENV:-$HOME/.local/share/ghell/venv}"
MODELS="${GHELL_MODELS:-$HOME/.local/share/ghell/models}"
BASE=https://github.com/k2-fsa/sherpa-onnx/releases/download

[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --disable-pip-version-check sherpa-onnx numpy

mkdir -p "$MODELS"
fetch() {  # $1=릴리스 태그 $2=모델 이름
  [ -d "$MODELS/$2" ] && { echo "있음: $2"; return; }
  echo "받는 중: $2"
  curl -fL --progress-bar "$BASE/$1/$2.tar.bz2" | tar xj -C "$MODELS"
}
fetch asr-models sherpa-onnx-zipformer-korean-2024-06-24
rm -f "$MODELS"/sherpa-onnx-zipformer-korean-2024-06-24/*-avg-1.onnx  # fp32 원본은 안 씀
fetch tts-models sherpa-onnx-supertonic-3-tts-int8-2026-05-11
echo "완료. 확인: ghell voice-test"
