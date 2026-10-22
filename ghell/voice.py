"""5층 음성 입출력. 녹음/재생은 이 기기의 PipeWire(pw-record)와 mpv, 인식/합성은 클라우드.

공급자(설정 [voice] stt / tts)
- local       : 이 기기에서 오픈소스 모델로 처리(sherpa-onnx: Zipformer 한국어 인식, Supertonic 3 합성).
                인터넷·API 키 불필요. 기본값. 설치는 scripts/install-voice.sh
- google-free : 키 없이 쓰는 구글 웹 음성 엔드포인트. 개인용 시험에는 충분하지만 공식 API가 아니라
                언제든 막힐 수 있고 배포용으로는 부적합하다.
- openai      : OpenAI 호환 API(키 필요, base_url 변경 가능). 배포 시 권장.
- none        : 끔
"""

import json
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from . import config

UA = "Mozilla/5.0 (X11; Linux x86_64) ghell/0.1"


def _vcfg():
    return config.load()["voice"]


def _tmp(suffix):
    d = config.data_dir() / "run"
    d.mkdir(exist_ok=True)
    return Path(tempfile.mktemp(suffix=suffix, dir=d))


# ---------- 녹음 ----------

def record(stop_on_enter=True, seconds=None):
    """마이크 녹음. Enter를 누르면(또는 seconds가 지나면) 멈추고 wav 경로를 돌려준다."""
    v = _vcfg()
    wav = _tmp(".wav")
    proc = subprocess.Popen([*v["record_command"], str(wav)], stderr=subprocess.DEVNULL)
    limit = seconds or v["max_record_seconds"]
    try:
        if stop_on_enter and seconds is None:
            import select
            import sys
            t0 = time.monotonic()
            while time.monotonic() - t0 < limit:
                r, _, _ = select.select([sys.stdin], [], [], 0.2)
                if r:
                    sys.stdin.readline()
                    break
        else:
            time.sleep(limit)
    finally:
        proc.send_signal(signal.SIGINT)  # wav 헤더를 마무리하게 SIGINT로 멈춘다
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    return wav


def _to_flac16k(path):
    out = _tmp(".flac")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(path), "-ar", "16000",
                    "-ac", "1", str(out)], check=True)
    return out


# ---------- 로컬 엔진(venv 하위 프로세스, 모델은 프로세스당 한 번만 적재) ----------

_local = None
_local_lock = threading.Lock()


def _local_call(req):
    with _local_lock:  # 웹 서버처럼 여러 스레드가 부를 때 요청/응답 줄이 섞이지 않게
        return _local_call_unlocked(req)


def _local_call_unlocked(req):
    global _local
    v = _vcfg()
    if _local is None or _local.poll() is not None:
        py = config.expand(v["local_venv"]) / "bin" / "python"
        if not py.exists():
            raise RuntimeError("로컬 음성 엔진이 없습니다. scripts/install-voice.sh 를 먼저 실행하세요")
        root = Path(__file__).resolve().parent.parent
        env = dict(os.environ, PYTHONPATH=str(root),
                   GHELL_VOICE_MODELS=str(config.expand(v["local_models_dir"])),
                   GHELL_VOICE_THREADS=str(v["local_threads"]),
                   GHELL_TTS_SPEAKER=str(v["local_tts_speaker"]),
                   GHELL_TTS_SPEED=str(v["local_tts_speed"]),
                   GHELL_TTS_LANG=v["language"][:2])
        _local = subprocess.Popen([str(py), "-m", "ghell.local_voice", "serve"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
    _local.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
    _local.stdin.flush()
    line = _local.stdout.readline()
    if not line:
        raise RuntimeError("로컬 음성 엔진이 응답 없이 종료됐습니다")
    res = json.loads(line)
    if "error" in res:
        raise RuntimeError(f"로컬 음성 엔진 오류: {res['error']}")
    return res


# ---------- 인식(STT) ----------

def transcribe(path):
    v = _vcfg()
    if v["stt"] == "local":
        return _local_call({"op": "stt", "path": str(path)})["text"]
    if v["stt"] == "google-free":
        return _stt_google(path, v)
    if v["stt"] == "openai":
        return _stt_openai(path, v)
    raise RuntimeError("음성 인식이 꺼져 있습니다(voice.stt = none)")


# 구글 크롬 웹 음성 API의 공개 키(브라우저/오픈소스 라이브러리들이 쓰는 값). 개인 시험용.
_GOOGLE_FREE_KEY = "AIzaSyBOti4mM-6x9WDnZIjIeyEU21OpBXqWBgw"


def _stt_google(path, v):
    flac = _to_flac16k(path)
    url = ("http://www.google.com/speech-api/v2/recognize?" + urllib.parse.urlencode(
        {"client": "chromium", "lang": v["language"], "key": _GOOGLE_FREE_KEY, "output": "json"}))
    req = urllib.request.Request(url, data=flac.read_bytes(), headers={
        "Content-Type": "audio/x-flac; rate=16000", "User-Agent": UA})
    try:
        body = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    finally:
        flac.unlink(missing_ok=True)
    best = ""
    for line in body.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        for r in d.get("result", []):
            alts = r.get("alternative") or []
            if alts:
                best = alts[0].get("transcript", best)
    return best.strip()


def _openai_key(v):
    key = os.environ.get(v["openai_api_key_env"], "")
    if not key:
        raise RuntimeError(f"환경변수 {v['openai_api_key_env']} 에 API 키가 없습니다")
    return key


def _stt_openai(path, v):
    boundary = uuid.uuid4().hex
    data = Path(path).read_bytes()
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{v['openai_stt_model']}\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n{v['language'][:2]}\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n"
            f"Content-Type: audio/wav\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(v["openai_base_url"].rstrip("/") + "/audio/transcriptions", data=body, headers={
        "Authorization": f"Bearer {_openai_key(v)}", "Content-Type": f"multipart/form-data; boundary={boundary}"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())["text"].strip()


# ---------- 합성(TTS) ----------

def speech_text(md):
    """마크다운을 소리 내 읽기 좋은 평문으로."""
    t = re.sub(r"```.*?```", " ", md, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"^\s*[#>*\-+|]+\s*", "", t, flags=re.M)
    t = re.sub(r"[*_~|]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def _chunks(text, n=180):
    """google-free TTS는 한 번에 200자 남짓만 받아서 문장 단위로 나눈다."""
    parts, cur = [], ""
    for s in re.split(r"(?<=[.!?…])\s+", text):
        while len(s) > n:
            cut = s.rfind(" ", 0, n)
            cut = cut if cut > 0 else n
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(s[:cut])
            s = s[cut:].strip()
        if cur and len(cur) + 1 + len(s) > n:
            parts.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        parts.append(cur)
    return parts


def synthesize(text):
    """텍스트 → 오디오 파일 경로 목록."""
    v = _vcfg()
    text = speech_text(text)
    if not text or v["tts"] == "none":
        return []
    if v["tts"] == "local":
        f = _tmp(".wav")
        _local_call({"op": "tts", "text": text, "path": str(f)})
        return [f]
    if v["tts"] == "google-free":
        files = []
        for c in _chunks(text):
            url = "https://translate.google.com/translate_tts?" + urllib.parse.urlencode(
                {"ie": "UTF-8", "tl": v["language"][:2], "client": "tw-ob", "q": c})
            f = _tmp(".mp3")
            f.write_bytes(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}),
                                                 timeout=30).read())
            files.append(f)
        return files
    if v["tts"] == "openai":
        req = urllib.request.Request(
            v["openai_base_url"].rstrip("/") + "/audio/speech",
            data=json.dumps({"model": v["openai_tts_model"], "voice": v["openai_tts_voice"],
                             "input": text, "response_format": "mp3"}).encode(),
            headers={"Authorization": f"Bearer {_openai_key(v)}", "Content-Type": "application/json"})
        f = _tmp(".mp3")
        f.write_bytes(urllib.request.urlopen(req, timeout=120).read())
        return [f]
    raise RuntimeError(f"알 수 없는 tts 공급자 {v['tts']}")


def play(files, extra=()):
    if not files:
        return
    try:
        subprocess.run([*_vcfg()["player_command"], *extra, *map(str, files)])
    finally:
        for f in files:
            Path(f).unlink(missing_ok=True)


def say(text, extra=()):
    play(synthesize(text), extra)
