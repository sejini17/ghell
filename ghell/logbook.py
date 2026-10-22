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


def _read_file(p, session=None):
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


def read(day=None, session=None):
    if day:
        return _read_file(_path(day), session)
    if session:
        # 날짜를 안 정했는데 세션은 정했다 = 그 대화를 이어 보려는 것이다. 자정을 넘겨 파일이
        # 바뀌었어도(하루 한 파일) 같은 세션 id가 적힌 모든 날짜를 이어 붙여서 끊기지 않게 한다.
        d = config.data_dir() / "logs"
        out = []
        for p in sorted(d.glob("*.jsonl")) if d.exists() else []:
            out.extend(_read_file(p, session))
        return out
    return _read_file(_path(None))


def usage_today():
    """오늘 궬이 답한 횟수, 쓴 모델(가장 최근 것), 합산 비용(달러, 모델이 비용을 보고할 때만)."""
    model, cost, n = None, 0.0, 0
    for r in read():
        if r.get("actor") == "agent" and r.get("action") == "answer" and not r.get("branched"):
            n += 1
            if r.get("model"):
                model = r["model"]
            if isinstance(r.get("total_cost_usd"), (int, float)):
                cost += r["total_cost_usd"]
    return {"model": model, "cost_usd": round(cost, 4), "answers": n}


class Timer:
    def __enter__(self):
        self.t = time.monotonic()
        return self

    def __exit__(self, *a):
        self.ms = int((time.monotonic() - self.t) * 1000)
