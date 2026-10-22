"""변경 제안 저장소. agent-sh의 sys_propose가 쓰고, 터미널(ask)과 웹 화면이 읽어서 승인/거절한다."""

import json
import subprocess

from . import config, logbook


def _file(session):
    d = config.data_dir() / "proposals"
    d.mkdir(exist_ok=True)
    return d / f"{session or 'default'}.jsonl"


def add(session, prop):
    with open(_file(session), "a", encoding="utf-8") as f:
        f.write(json.dumps(prop, ensure_ascii=False) + "\n")


def load(session):
    f = _file(session)
    if not f.exists():
        return []
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]


def remove(session, pid):
    rest = [p for p in load(session) if p["id"] != pid]
    f = _file(session)
    if rest:
        f.write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in rest), encoding="utf-8")
    else:
        f.unlink(missing_ok=True)


def get(session, pid):
    return next((p for p in load(session) if p["id"] == pid), None)


def reject(session, pid):
    p = get(session, pid)
    if p:
        logbook.write("user", "reject", "", session=session, proposal=p)
        remove(session, pid)
    return p


def approve_captured(session, pid, timeout=600, via="web"):
    """웹 화면용: 승인된 명령을 실행하고 출력을 모아 돌려준다(터미널이 없어 sudo 암호 입력은 불가)."""
    p = get(session, pid)
    if not p:
        return None
    logbook.write("user", "approve", "", session=session, proposal=p, via=via)
    with logbook.Timer() as t:
        try:
            r = subprocess.run(p["command"], capture_output=True, text=True, timeout=timeout,
                               stdin=subprocess.DEVNULL)
            code, out = r.returncode, (r.stdout + r.stderr)[-8000:]
        except FileNotFoundError:
            code, out = 127, f"프로그램을 찾을 수 없습니다: {p['command'][0]}"
        except subprocess.TimeoutExpired:
            code, out = -1, f"{timeout}초 안에 끝나지 않아 중단했습니다"
    logbook.write("ghell", "execute", p["why"], session=session, command=p["command"],
                  exit_code=code, ms=t.ms, via=via)
    remove(session, pid)
    return {"proposal": p, "exit_code": code, "output": out}
