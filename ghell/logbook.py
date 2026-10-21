"""실행 로그: 누가, 무엇을, 왜, 결과. 하루 한 파일 JSONL(<data_dir>/logs/YYYY-MM-DD.jsonl)."""

import json
import os
import time
from datetime import datetime

from . import config


def _path(day=None):
    d = config.data_dir() / "logs"
    d.mkdir(exist_ok=True)
    return d / f"{day or datetime.now().strftime('%Y-%m-%d')}.jsonl"


def write(actor, action, why="", session=None, **fields):
    rec = {
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
        "session": session or os.environ.get("GHELL_SESSION", ""),
        "actor": actor,      # user | agent | ghell
        "action": action,    # ask, answer, sys_read, catalog_search, propose, approve, ...
        "why": why,
        **fields,
    }
    with open(_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def read(day=None, session=None):
    p = _path(day)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if session and r.get("session") != session:
            continue
        out.append(r)
    return out


class Timer:
    def __enter__(self):
        self.t = time.monotonic()
        return self

    def __exit__(self, *a):
        self.ms = int((time.monotonic() - self.t) * 1000)
