"""로컬(오프라인) 음성 엔진: sherpa-onnx.

- 인식: Zipformer 한국어(k2-fsa, int8)
- 합성: Supertonic 3(Supertone, int8, 31개 언어, 화자 10명)

sherpa-onnx와 numpy는 궬 전용 venv(scripts/install-voice.sh)에만 있으므로, 이 파일은 그 venv의
파이썬으로 따로 실행된다. 궬 본체(표준 라이브러리만 씀)는 voice.py에서 하위 프로세스로 부른다.

  python -m ghell.local_voice stt <입력.wav>          → 인식한 글을 stdout으로
  python -m ghell.local_voice tts <출력.wav>          → stdin의 글을 합성해 wav로
  python -m ghell.local_voice serve                   → 줄 단위 JSON 요청을 계속 처리(모델을 한 번만 적재)
"""

import json
import os
import sys
import wave

import numpy as np
import sherpa_onnx as so

MODELS = os.path.expanduser(os.environ.get("GHELL_VOICE_MODELS", "~/.local/share/ghell/models"))
STT_DIR = os.environ.get("GHELL_STT_MODEL", "sherpa-onnx-zipformer-korean-2024-06-24")
TTS_DIR = os.environ.get("GHELL_TTS_MODEL", "sherpa-onnx-supertonic-3-tts-int8-2026-05-11")
THREADS = int(os.environ.get("GHELL_VOICE_THREADS", "4"))

_rec = _tts = None


def recognizer():
    global _rec
    if _rec is None:
        d = os.path.join(MODELS, STT_DIR) + "/"
        _rec = so.OfflineRecognizer.from_transducer(
            encoder=d + "encoder-epoch-99-avg-1.int8.onnx", decoder=d + "decoder-epoch-99-avg-1.int8.onnx",
            joiner=d + "joiner-epoch-99-avg-1.int8.onnx", tokens=d + "tokens.txt", num_threads=THREADS)
    return _rec


def synthesizer():
    global _tts
    if _tts is None:
        d = os.path.join(MODELS, TTS_DIR) + "/"
        _tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
            supertonic=so.OfflineTtsSupertonicModelConfig(
                duration_predictor=d + "duration_predictor.int8.onnx", text_encoder=d + "text_encoder.int8.onnx",
                vector_estimator=d + "vector_estimator.int8.onnx", vocoder=d + "vocoder.int8.onnx",
                tts_json=d + "tts.json", unicode_indexer=d + "unicode_indexer.bin", voice_style=d + "voice.bin"),
            num_threads=THREADS)))
    return _tts


def stt(path):
    with wave.open(path) as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError("16비트 PCM wav만 받습니다")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    st = recognizer().create_stream()
    st.accept_waveform(sr, x)
    recognizer().decode_stream(st)
    return st.result.text.strip()


def tts(text, out, speaker=0, speed=1.0, steps=5):
    g = so.GenerationConfig()
    g.sid, g.speed, g.num_steps = int(speaker), float(speed), int(steps)
    g.extra = {"lang": os.environ.get("GHELL_TTS_LANG", "ko")}
    a = synthesizer().generate(text, g)
    pcm = (np.clip(np.asarray(a.samples), -1, 1) * 32767).astype("<i2")
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(a.sample_rate)
        w.writeframes(pcm.tobytes())
    return out


def _opts():
    return dict(speaker=os.environ.get("GHELL_TTS_SPEAKER", "0"), speed=os.environ.get("GHELL_TTS_SPEED", "1.0"))


def main(argv):
    cmd = argv[0] if argv else ""
    if cmd == "stt":
        print(stt(argv[1]))
    elif cmd == "tts":
        tts(sys.stdin.read().strip(), argv[1], **_opts())
    elif cmd == "serve":
        for line in sys.stdin:
            try:
                req = json.loads(line)
                if req["op"] == "stt":
                    res = {"text": stt(req["path"])}
                else:
                    res = {"path": tts(req["text"], req["path"], **_opts())}
            except Exception as e:
                res = {"error": f"{type(e).__name__}: {e}"}
            print(json.dumps(res, ensure_ascii=False), flush=True)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
