"""4층 에이전트 코어. 두뇌 공급자를 바꿀 수 있게 이 파일 한 곳에만 모았다.

지금 구현: claude-code — 설치된 `claude` CLI를 헤드리스(-p)로 돌리고, 내장 도구는 전부 끄고
agent-sh MCP 서버의 도구만 쥐여 준다. 다른 공급자(API 직접 호출, 로컬 모델)는
ask(question, session, voice, on_step) 시그니처만 맞추면 된다.
"""

import json
import os
import subprocess
import sys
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
    ]
    if voice:
        lines.append("- 지금은 음성으로 읽어 줄 답입니다. 마크다운·표·코드블록·목록 기호 없이 2~4문장의 말투로 답합니다.")
    return "\n".join(lines)


def _mcp_config(session):
    root = Path(__file__).resolve().parent.parent
    cfg = {"mcpServers": {"agent-sh": {
        "type": "stdio", "command": sys.executable, "args": ["-m", "ghell.mcp_server"],
        "env": {"PYTHONPATH": str(root), "GHELL_SESSION": session,
                **({"GHELL_CONFIG": os.environ["GHELL_CONFIG"]} if "GHELL_CONFIG" in os.environ else {})},
    }}}
    p = config.data_dir() / "run" / f"mcp-{session}.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(cfg))
    return p


def ask(question, session, voice=False, on_step=None):
    b = config.load()["brain"]
    if b["provider"] != "claude-code":
        raise SystemExit(f"두뇌 공급자 '{b['provider']}' 는 아직 구현되지 않았습니다")
    mcp = _mcp_config(session)
    argv = [b["command"], "-p", question,
            "--output-format", "stream-json", "--verbose",
            "--mcp-config", str(mcp), "--strict-mcp-config",
            "--tools", "", "--setting-sources", "",
            "--allowedTools", *[f"mcp__agent-sh__{t}" for t in TOOL_NAMES],
            "--system-prompt", system_prompt(voice),
            "--max-turns", str(b["max_turns"]),
            "--no-session-persistence"]
    if b.get("model"):
        argv += ["--model", b["model"]]
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            stdin=subprocess.DEVNULL, cwd=str(config.data_dir()))
    answer, info = "", {}
    for line in proc.stdout:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            info["model"] = ev.get("model")
        elif ev.get("type") == "assistant":
            for c in ev.get("message", {}).get("content", []):
                if c.get("type") == "tool_use" and on_step:
                    on_step(c["name"].removeprefix("mcp__agent-sh__"), c.get("input", {}))
        elif ev.get("type") == "result":
            answer = ev.get("result") or ""
            info.update({k: ev.get(k) for k in ("subtype", "num_turns", "duration_ms", "total_cost_usd", "is_error")})
    proc.wait()
    if proc.returncode and not answer:
        err = proc.stderr.read()[-1500:]
        raise RuntimeError(f"두뇌 실행 실패(exit {proc.returncode}): {err}")
    return answer, info
