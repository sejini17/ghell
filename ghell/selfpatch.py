"""관리자 모드의 '궬 자체 수정'. 에이전트는 수정안(patch)을 제안만 하고, 파일은 사람이 '적용'을 눌러야 바뀐다.

수정안 = (저장소 안 상대경로, 바꿀 원문 old, 새 내용 new). old가 비어 있으면 새 파일.
적용할 때 원문이 여전히 정확히 한 번 있는지 다시 확인하고, 적용 뒤 문법 검사·테스트를 돌린다.
"""

import difflib
import os
import subprocess
import sys
from pathlib import Path

from . import config, logbook, proposals

REPO = Path(__file__).resolve().parent.parent


class PatchError(Exception):
    pass


def _target(rel):
    if not rel or os.path.isabs(rel):
        raise PatchError("path는 궬 저장소 기준 상대경로여야 합니다(예: ghell/web/app.js)")
    p = (REPO / rel).resolve()
    if REPO not in p.parents:
        raise PatchError("궬 저장소 밖은 고칠 수 없습니다")
    if ".git" in p.relative_to(REPO).parts:
        raise PatchError(".git 안은 고칠 수 없습니다")
    return p


def _apply_text(p, old, new):
    if not old:
        if p.exists():
            raise PatchError(f"{p.relative_to(REPO)} 이(가) 이미 있습니다. 고치려면 old에 바꿀 원문을 넣으세요")
        return new
    if not p.exists():
        raise PatchError(f"{p.relative_to(REPO)} 이(가) 없습니다")
    text = p.read_text(encoding="utf-8")
    n = text.count(old)
    if n != 1:
        raise PatchError(f"바꿀 원문이 파일에 {n}번 있습니다. 정확히 한 번 나오는 부분을 old로 주세요")
    return text.replace(old, new, 1)


def make(rel, old, new):
    """검증하고 diff를 만든다(파일은 안 바꿈)."""
    p = _target(rel)
    after = _apply_text(p, old, new)
    before = p.read_text(encoding="utf-8") if p.exists() else ""
    diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        f"a/{rel}", f"b/{rel}", n=3))
    if not diff:
        raise PatchError("바뀌는 내용이 없습니다")
    return diff


def checks():
    """적용 뒤 자동 검사: 파이썬 문법, JS 문법, 정책 테스트."""
    out, ok = [], True
    py = [str(f) for f in REPO.rglob("*.py") if ".git" not in f.parts]
    for name, argv in [("파이썬 문법", [sys.executable, "-m", "py_compile", *py]),
                       ("JS 문법", ["node", "--check", str(REPO / "ghell/web/app.js")]),
                       ("테스트", [sys.executable, "-m", "unittest", "discover", "-q", "tests"])]:
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=120, cwd=REPO)
            good = r.returncode == 0
            msg = (r.stdout + r.stderr).strip()[-1500:]
        except FileNotFoundError as e:
            good, msg = True, f"건너뜀({e.filename} 없음)"
        ok &= good
        out.append({"name": name, "ok": good, "output": msg})
    return ok, out


def apply(session, pid, via="web"):
    p = proposals.get(session, pid)
    if not p or p.get("kind") != "patch":
        return None
    logbook.write("user", "approve", "", session=session, proposal={k: p[k] for k in ("id", "path", "why")}, via=via)
    try:
        target = _target(p["path"])
        after = _apply_text(target, p["old"], p["new"])
    except PatchError as e:
        proposals.remove(session, pid)
        return {"applied": False, "error": str(e)}
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".ghell-tmp")
    tmp.write_text(after, encoding="utf-8")
    os.replace(tmp, target)
    ok, results = checks()
    logbook.write("ghell", "self_patch", p["why"], session=session, path=p["path"], checks_ok=ok, via=via)
    proposals.remove(session, pid)
    return {"applied": True, "checks_ok": ok, "checks": results}


def apply_all(session, via="web"):
    """대기 중인 수정안을 만든 순서대로 전부 적용한다. 검사(문법·테스트)는 마지막에 한 번만 돌린다."""
    results = []
    for p in [x for x in proposals.load(session) if x.get("kind") == "patch"]:
        logbook.write("user", "approve", "", session=session, proposal={k: p[k] for k in ("id", "path", "why")}, via=via)
        try:
            target = _target(p["path"])
            after = _apply_text(target, p["old"], p["new"])
        except PatchError as e:
            proposals.remove(session, p["id"])
            results.append({"id": p["id"], "path": p["path"], "applied": False, "error": str(e)})
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".ghell-tmp")
        tmp.write_text(after, encoding="utf-8")
        os.replace(tmp, target)
        proposals.remove(session, p["id"])
        results.append({"id": p["id"], "path": p["path"], "applied": True})
    ok, out = checks() if any(r["applied"] for r in results) else (True, [])
    logbook.write("ghell", "self_patch_all", "", session=session, applied=sum(r["applied"] for r in results),
                  failed=sum(not r["applied"] for r in results), checks_ok=ok, via=via)
    return {"results": results, "checks_ok": ok, "checks": out}


# ---------- 저장소 단위 작업(관리자 창 버튼) ----------

def _git(*args, timeout=60):
    r = subprocess.run(["git", *args], capture_output=True, text=True, timeout=timeout, cwd=REPO)
    return r.returncode, (r.stdout + r.stderr).strip()


def status():
    _, st = _git("status", "--short")
    _, stat = _git("diff", "--stat")
    _, diff = _git("diff")
    return {"files": [l for l in st.splitlines() if l.strip()], "stat": stat, "diff": diff[-60000:]}


def list_files(q, n=15):
    """@파일 자동완성: 저장소 안 파일 경로 중 q를 포함하는 것(짧은 순). 개인 정보 이름 패턴은 뺀다."""
    import fnmatch
    deny = config.load()["policy"]["deny_names"]
    q = q.lower()
    out = []
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules")]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), REPO)
            if q in rel.lower() and not any(fnmatch.fnmatch(f, p) for p in deny):
                out.append(rel)
    return sorted(out, key=lambda r: (len(r), r))[:n]


def suggest_message():
    """저장 전 커밋 메시지 초안. claude로 변경을 요약하고, 안 되면 오늘 적용한 수정안의 이유로 만든다."""
    st = status()
    if not st["files"]:
        return {"message": "", "source": "none"}
    cfg = config.load()["brain"]
    prompt = ("다음은 '궬' 저장소의 저장 안 한 변경입니다. 커밋 메시지를 한국어 한 줄(72자 이내, 마침표 없이)로만 쓰세요. "
              "무엇을 왜 바꿨는지 핵심만. 따옴표·설명·마크다운 없이 메시지 한 줄만 출력하세요.\n\n"
              f"[변경 파일]\n{chr(10).join(st['files'])}\n\n[diff]\n{st['diff'][:12000]}")
    argv = [cfg["command"], "-p", prompt, "--no-session-persistence", "--tools", "", "--setting-sources", "",
            "--max-turns", "1", "--system-prompt", "당신은 커밋 메시지 한 줄만 출력하는 도우미입니다."]
    model = cfg.get("admin_model") or cfg.get("model")
    if model:
        argv += ["--model", model]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=90, cwd=REPO, stdin=subprocess.DEVNULL)
        line = next((l.strip().strip("\"'`") for l in r.stdout.splitlines() if l.strip()), "")
        if r.returncode == 0 and line:
            return {"message": line[:100], "source": "ai"}
    except (OSError, subprocess.TimeoutExpired):
        pass
    whys = []
    for rec in logbook.read():
        p = rec.get("proposal")
        if rec.get("action") == "approve" and isinstance(p, dict) and p.get("why") and p["why"] not in whys:
            whys.append(p["why"])
    if whys:
        return {"message": "; ".join(whys[-3:])[:100], "source": "log"}
    names = [l.split()[-1] for l in st["files"]]
    return {"message": f"수정: {', '.join(names[:3])}" + (f" 외 {len(names) - 3}개" if len(names) > 3 else ""), "source": "files"}


def commit(message, push=True):
    if not status()["files"]:
        return {"ok": False, "output": "저장할 변경이 없습니다"}
    _git("add", "-A")
    code, out = _git("-c", "user.name=ghell-admin", "commit", "-m", message or "관리자 창에서 궬 수정")
    res = {"ok": code == 0, "output": out}
    if code == 0 and push:
        pc, po = _git("push", "-q", timeout=120)
        res["pushed"] = pc == 0
        res["push_output"] = po
    logbook.write("user", "self_commit", message, session="admin", ok=res["ok"], pushed=res.get("pushed"))
    return res


def revert():
    """저장 안 한 변경을 stash로 치운다(지우지 않음: git stash list 로 되살릴 수 있음)."""
    if not status()["files"]:
        return {"ok": True, "output": "되돌릴 변경이 없습니다"}
    code, out = _git("stash", "push", "-u", "-m", "ghell-admin-revert")
    logbook.write("user", "self_revert", "", session="admin", ok=code == 0)
    return {"ok": code == 0, "output": out + "\n(되살리기: git stash pop)"}
