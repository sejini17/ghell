"""4층 에이전트 코어. 두뇌 공급자를 바꿀 수 있게 이 파일 한 곳에만 모았다.

지금 구현: claude-code — 설치된 `claude` CLI를 헤드리스(-p)로 돌리고, 내장 도구는 전부 끄고
agent-sh MCP 서버의 도구만 쥐여 준다. 다른 공급자(API 직접 호출, 로컬 모델)는
ask(question, session, voice, on_step) 시그니처만 맞추면 된다.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import config

TOOL_NAMES = ["catalog_search", "catalog_describe", "sys_read", "sys_propose"]


def system_prompt(voice=False):
    cfg = config.load()
    who = cfg["user"]["name"]
    lines = [
        "당신은 '궬(Ghell)', 이 리눅스 기기(CachyOS/Arch 계열)의 에이전트 쉘입니다.",
        f"사용자{'(' + who + ')' if who else ''}의 질문에 이 기기를 직접 조회해서 사실로 답합니다.",
        "규칙:",
        "- 추측하지 말고 sys_read로 확인한 뒤 답합니다. 어떤 명령을 쓸지 모르면 catalog_search/catalog_describe로 찾습니다.",
        "- sys_read는 조회만 됩니다. 설치·삭제·설정 변경·서비스 재시작이 필요하면 sys_propose로 제안만 하고, 직접 실행했다고 말하지 않습니다.",
        "- 거부(denied)되면 다른 조회 방법을 찾거나, 왜 못 보는지 솔직히 말합니다.",
        "- 모든 도구 호출의 why에 이유를 한국어 한 문장으로 적습니다(실행 로그에 남습니다).",
        "- 답은 한국어로, 결론부터 짧게. 근거가 된 숫자나 명령을 한두 개 곁들입니다.",
        "- 입력은 음성 인식으로 받아 적은 글일 수 있어 오인식이 섞여 있습니다(예: '목소리'가 '목걸이'로). 문맥으로 가장 그럴듯한 뜻을 골라 답하고, 해석이 정말 갈릴 때만 한 줄로 되묻습니다.",
    ]
    if voice:
        lines.append("- 지금은 음성으로 읽어 줄 답입니다. 마크다운·표·코드블록·목록 기호 없이 2~4문장의 말투로 답합니다.")
    return "\n".join(lines)


def _mcp_config(session, admin=False):
    root = Path(__file__).resolve().parent.parent
    cfg = {"mcpServers": {"agent-sh": {
        "type": "stdio", "command": sys.executable, "args": ["-m", "ghell.mcp_server"],
        "env": {"PYTHONPATH": str(root), "GHELL_SESSION": session, "GHELL_MODE": "admin" if admin else "user",
                **({"GHELL_CONFIG": os.environ["GHELL_CONFIG"]} if "GHELL_CONFIG" in os.environ else {})},
    }}}
    p = config.data_dir() / "run" / f"mcp-{session}.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(cfg))
    return p


REPO = Path(__file__).resolve().parent.parent


def admin_prompt():
    return "\n".join([
        "당신은 '궬(Ghell)'의 관리자 모드입니다. 이 기기의 주인이 궬 자체를 고치거나 넓히려고 이 창을 씁니다.",
        f"궬 소스 저장소는 {REPO} 이고 작업 폴더도 여기입니다. 구조는 README.md, 할 일은 TODO.md에 있습니다.",
        "할 수 있는 일:",
        "- Read/Glob/Grep으로 파일 읽기(개인 키·토큰 폴더는 막혀 있음), sys_read로 기기 조회.",
        "- 궬 소스를 고칠 때는 ghell_patch로 수정안을 제안합니다. 파일은 사용자가 diff를 보고 '적용'을 눌러야 바뀌고,",
        "  적용하면 문법 검사와 테스트가 자동으로 돌아갑니다. 직접 파일을 쓰거나 명령을 실행할 수는 없습니다.",
        "- 저장소 밖을 바꾸는 일(패키지 설치, 시스템 설정, 서비스 재시작)은 sys_propose로 제안합니다.",
        "규칙:",
        "- 수정 전에 관련 파일을 읽고, 주변 코드 스타일을 따릅니다. 수정안은 작게, 한 가지씩.",
        "- policy.py의 안전장치를 풀거나 넓히는 수정은 무엇이 위험해지는지 먼저 설명하고, 사용자가 동의한 뒤에만 제안합니다.",
        "- 서버 코드(.py)를 고치면 적용 후 '궬 다시 시작'을 눌러야 반영되고, 화면 파일(ghell/web/)은 새로고침이면 된다고 알려 줍니다.",
        "- 답은 한국어로, 어떤 수정안을 몇 개 냈는지와 이유를 짧게.",
    ])


def _limits_file():
    return config.data_dir() / "limits.json"


def load_limits():
    """claude가 알려 준 구독 한도 창(5시간·주간)의 마지막 값. {"five_hour": {"utilization": 0~1, "resetsAt": epoch}, ...}"""
    try:
        d = json.loads(_limits_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_limits(rl):
    """stream-json의 rate_limit_event에서 한도 창별 사용 비율과 초기화 시각을 뽑아 저장한다."""
    wins = {}
    for k, w in (rl.get("unifiedWindows") or {}).items():
        if isinstance(w, dict) and isinstance(w.get("utilization"), (int, float)):
            wins[k] = {"utilization": w["utilization"], "resetsAt": w.get("resetsAt")}
    t = rl.get("rateLimitType")
    if t and t not in wins and isinstance(rl.get("utilization"), (int, float)):
        wins[t] = {"utilization": rl["utilization"], "resetsAt": rl.get("resetsAt")}
    if not wins:
        return
    cur = load_limits()
    cur.update(wins)
    cur["updated"] = int(time.time())
    try:
        _limits_file().write_text(json.dumps(cur), encoding="utf-8")
    except OSError:
        pass


def _admin_read_denies():
    return [f"Read(/{config.expand(d)}/**)" for d in config.load()["policy"]["deny_paths"]]


def ask(question, session, voice=False, on_step=None, admin=False, claude_session=None, resume=False,
        model=None, on_event=None, effort=None, fork=False, images=None):
    """admin=True면 관리자 모드(코드 읽기 + 수정안 제안). claude_session(uuid)을 주면 대화를 이어 간다.

    model: 이번 질문에 쓸 모델(없으면 설정값). on_event(kind, data)는 화면용 실시간 알림:
    "proc"(자식 프로세스, 끝나면 None — 중단용), "text"(답 글자 조각), "step"(도구 호출, id 포함), "result"(도구 결과).
    """
    b = config.load()["brain"]
    if b["provider"] != "claude-code":
        raise SystemExit(f"두뇌 공급자 '{b['provider']}' 는 아직 구현되지 않았습니다")
    mcp = _mcp_config(session, admin)
    names = TOOL_NAMES + (["ghell_patch"] if admin else [])
    mcp_tools = [f"mcp__agent-sh__{t}" for t in names]
    argv = [b["command"], "-p", question,
            "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--mcp-config", str(mcp), "--strict-mcp-config", "--setting-sources", ""]
    if admin:
        # 쓰기·실행 도구는 주지 않는다. 읽기만 하고, 고치는 건 ghell_patch 제안 → 사람이 적용.
        argv += ["--tools", "Read,Glob,Grep", "--permission-mode", "dontAsk",
                 "--allowedTools", *mcp_tools, "Read", "Glob", "Grep",
                 "--disallowedTools", *_admin_read_denies(),
                 "--system-prompt", admin_prompt(),
                 "--max-turns", str(b.get("admin_max_turns", 30))]
        cwd = REPO
    else:
        argv += ["--tools", "", "--allowedTools", *mcp_tools,
                 "--system-prompt", system_prompt(voice),
                 "--max-turns", str(b["max_turns"])]
        cwd = config.data_dir()
    if claude_session:
        if resume:
            argv += ["--resume", claude_session] + (["--fork-session"] if fork else [])  # fork: 원본은 그대로 두고 복사본에서 이어 감
        else:
            argv += ["--session-id", claude_session]
    else:
        argv += ["--no-session-persistence"]
    model = model or (b.get("admin_model") if admin else None) or b.get("model")
    if model:
        argv += ["--model", model]
    if effort in ("low", "medium", "high", "xhigh", "max"):
        argv += ["--effort", effort]
    if images:
        del argv[2]  # 질문은 인자 대신 stdin의 stream-json 메시지(글+이미지)로 보낸다
        argv += ["--input-format", "stream-json"]
    if b.get("fallback_model"):
        argv += ["--fallback-model", b["fallback_model"]]
    if admin and b.get("admin_add_dirs"):  # 설정에 적은 폴더만 관리자 모드가 추가로 읽을 수 있다(기본: 없음). 반드시 마지막 옵션
        argv += ["--add-dir", *[str(config.expand(d)) for d in b["admin_add_dirs"]]]
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            stdin=subprocess.PIPE if images else subprocess.DEVNULL, cwd=str(cwd))
    if images:
        content = [{"type": "text", "text": question}] + [
            {"type": "image", "source": {"type": "base64", "media_type": i["media_type"], "data": i["data"]}} for i in images]
        try:
            proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n")
            proc.stdin.close()
        except OSError:
            pass
    emit = on_event or (lambda kind, data: None)
    emit("proc", proc)
    answer, info, partial = "", {}, ""
    try:
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            kind = ev.get("type")
            if kind == "system" and ev.get("subtype") == "init":
                info["model"] = ev.get("model")
                info["claude_session_id"] = ev.get("session_id")  # fork하면 새 id가 생기므로 받아 둔다
            elif kind == "stream_event":
                d = ev.get("event") or {}
                delta = d.get("delta") or {}
                if d.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                    partial += delta.get("text", "")
                    emit("text", {"text": delta.get("text", "")})
                elif d.get("type") == "content_block_delta" and delta.get("type") == "thinking_delta":
                    emit("thinking", {"text": delta.get("thinking", "")})
            elif kind == "assistant":
                for c in ev.get("message", {}).get("content", []):
                    if c.get("type") == "tool_use":
                        partial = ""  # 도구를 부르기 전의 중간 말은 답이 아니다
                        name = c["name"].removeprefix("mcp__agent-sh__")
                        if on_step:
                            on_step(name, c.get("input", {}))
                        emit("step", {"name": name, "input": c.get("input", {}), "id": c.get("id")})
            elif kind == "user":
                content = ev.get("message", {}).get("content")
                for c in content if isinstance(content, list) else []:
                    if isinstance(c, dict) and c.get("type") == "tool_result":
                        body = c.get("content")
                        if isinstance(body, list):
                            body = "\n".join(x.get("text", "") for x in body if isinstance(x, dict))
                        emit("result", {"id": c.get("tool_use_id"), "text": str(body or "")[:4000],
                                        "error": bool(c.get("is_error"))})
            elif kind == "rate_limit_event":
                _save_limits(ev.get("rate_limit_info") or {})
            elif kind == "result":
                answer = ev.get("result") or ""
                info.update({k: ev.get(k) for k in ("subtype", "num_turns", "duration_ms", "total_cost_usd", "is_error")})
    finally:
        proc.wait()
        emit("proc", None)
    if proc.returncode in (-15, -9) and not answer:  # 사용자가 중단(SIGTERM/SIGKILL)
        info["cancelled"] = True
        return partial, info
    if proc.returncode and not answer:
        err = proc.stderr.read()[-1500:]
        raise RuntimeError(f"두뇌 실행 실패(exit {proc.returncode}): {err}")
    return answer, info
