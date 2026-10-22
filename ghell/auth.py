"""관리자 잠금: 이 기기 사용자 계정의 로그인 암호로 확인한다.

암호는 PAM의 unix_chkpwd(setuid 도우미, 자기 계정 암호만 확인 가능)에 넘겨 확인하고, 궬은 어디에도 저장하지 않는다.
확인되면 임의 관리자 토큰을 발급한다(메모리에만, 기본 12시간, 서버를 다시 켜면 다시 물음).
"""

import getpass
import secrets
import shutil
import subprocess
import threading
import time

from . import config

_tokens = {}           # token -> 만료 시각
_fails = []            # 최근 실패 시각
_lock = threading.Lock()
MAX_FAILS, FAIL_WINDOW = 5, 600


def system_user():
    return config.load()["gui"].get("admin_user") or getpass.getuser()


def _check(password):
    helper = shutil.which("unix_chkpwd") or "/usr/bin/unix_chkpwd"
    try:
        r = subprocess.run([helper, system_user(), "nonull"], input=password.encode() + b"\0",
                           capture_output=True, timeout=15)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def login(password):
    """성공하면 (토큰, None), 실패하면 (None, 이유)."""
    now = time.time()
    with _lock:
        _fails[:] = [t for t in _fails if now - t < FAIL_WINDOW]
        if len(_fails) >= MAX_FAILS:
            return None, f"암호를 {MAX_FAILS}번 틀려서 10분 동안 잠겼습니다"
    if not password or not _check(password):
        with _lock:
            _fails.append(now)
        return None, "암호가 맞지 않습니다"
    tok = secrets.token_urlsafe(32)
    hours = float(config.load()["gui"].get("admin_hours", 12))
    with _lock:
        _tokens[tok] = now + hours * 3600
    return tok, None


def valid(tok):
    if not tok:
        return False
    with _lock:
        exp = _tokens.get(tok)
        if exp and exp > time.time():
            return True
        _tokens.pop(tok, None)
    return False


def logout(tok):
    with _lock:
        _tokens.pop(tok, None)
