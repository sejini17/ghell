#!/usr/bin/env python3
"""Matrix 방에 메시지를 보낸다(Element X 등으로 받음). 표준 라이브러리만 쓴다.

사용:  python3 scripts/matrix_send.py "보낼 메시지"
       python3 scripts/matrix_send.py --check        # 토큰·서버 확인(whoami), 메시지 안 보냄

설정: ~/.config/ghell/matrix.toml  ($GHELL_MATRIX 로 경로 변경)
    homeserver   = "https://matrix.example.org"
    access_token = "..."            # 봇 계정의 토큰
    room_id      = "!abcdef:example.org"   # 별칭(#a:b)이 아니라 방 ID

궬은 이 스크립트를 sys_propose 로 제안한다. 토큰은 저장소에 두지 않는다(정책이 ~/.config/ghell 읽기를 막음).
"""

import json
import os
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path


def load():
    p = Path(os.environ.get("GHELL_MATRIX", "~/.config/ghell/matrix.toml")).expanduser()
    if not p.exists():
        raise SystemExit(f"설정 파일이 없습니다: {p}")
    with open(p, "rb") as f:
        c = tomllib.load(f)
    for k in ("homeserver", "access_token", "room_id"):
        if not c.get(k):
            raise SystemExit(f"{p} 에 {k} 가 필요합니다")
    c["homeserver"] = c["homeserver"].rstrip("/")
    return c


def call(c, method, path, body=None):
    req = urllib.request.Request(
        c["homeserver"] + path, method=method,
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"Authorization": "Bearer " + c["access_token"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"Matrix 서버 오류 {e.code}: {detail}")
    except urllib.error.URLError as e:
        raise SystemExit(f"서버에 연결하지 못했습니다: {e.reason}")


def main(argv):
    c = load()
    if "--check" in argv:
        me = call(c, "GET", "/_matrix/client/v3/account/whoami")
        print(f"로그인 확인: {me.get('user_id')}")
        return
    msg = " ".join(argv).strip() or sys.stdin.read().strip()
    if not msg:
        raise SystemExit("보낼 메시지가 필요합니다")
    room = urllib.parse.quote(c["room_id"], safe="")
    txn = f"ghell-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    res = call(c, "PUT", f"/_matrix/client/v3/rooms/{room}/send/m.room.message/{txn}",
               {"msgtype": "m.text", "body": msg})
    print(f"전송 완료 event_id={res.get('event_id')}")


if __name__ == "__main__":
    main(sys.argv[1:])
