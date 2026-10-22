"""agent-sh MCP 서버(stdio, JSON-RPC 한 줄에 하나). 외부 의존성 없음.

도구
- catalog_search   : 카탈로그 검색
- catalog_describe : 프로그램/서비스 하나의 상세(사용법, 위험도, 출처)
- sys_read         : 조회 허용 목록 안의 명령(파이프 가능)을 즉시 실행
- sys_propose      : 변경 명령을 '제안'으로만 기록. 실행은 사용자가 ask 화면에서 승인해야 일어남
모든 호출은 실행 로그에 남는다.
"""

import json
import os
import sys
import uuid

from . import catalog, config, logbook, policy, proposals, selfpatch, sysexec

WHY = {"type": "string", "description": "이 호출을 하는 이유(실행 로그에 남음). 한국어 한 문장."}
ARGV = {"type": "array", "items": {"type": "string"}, "minItems": 1}

TOOLS = [
    {
        "name": "catalog_search",
        "description": "이 기기에 설치된 프로그램·서비스 카탈로그를 검색한다. 설명이 영어라 영어 키워드가 잘 맞는다"
                       "(예: 'disk usage', 'boot time', 'audio'). 결과의 risk는 read|change|network|privileged|destructive.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string"},
            "kind": {"type": "string", "enum": ["binary", "service", "user-service"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 30},
            "why": WHY}, "required": ["query", "why"]},
    },
    {
        "name": "catalog_describe",
        "description": "카탈로그 항목 하나의 상세: 요약, 패키지, man/rea에서 뽑은 사용법, 위험도, "
                       "sys_read로 바로 실행 가능한지(read_allowed).",
        "inputSchema": {"type": "object", "properties": {
            "name": {"type": "string"}, "why": WHY}, "required": ["name", "why"]},
    },
    {
        "name": "sys_read",
        "description": "조회 전용 명령을 실행한다. 셸이 아니므로 command는 argv 배열이고, 파이프는 pipeline에 단계별 argv를 "
                       "넣는다(예: [[\"du\",\"-xh\",\"--max-depth=1\",\"/home\"],[\"sort\",\"-rh\"],[\"head\",\"-15\"]]). "
                       "글롭(*)·리다이렉트·변수 확장은 없다. 허용 목록 밖이거나 쓰기 옵션이 있으면 거부되고 이유가 돌아온다.",
        "inputSchema": {"type": "object", "properties": {
            "command": dict(ARGV, description="단일 명령 argv"),
            "pipeline": {"type": "array", "items": ARGV, "description": "파이프 단계들(command 대신)"},
            "why": WHY}, "required": ["why"]},
    },
    {
        "name": "sys_propose",
        "description": "설치·삭제·설정 변경·서비스 재시작처럼 기기를 바꾸는 명령을 사용자에게 제안한다. 여기서는 실행되지 않고, "
                       "대화가 끝난 뒤 사용자가 승인하면 그때 실행된다. 꼭 필요한 최소 명령만, 하나씩 제안한다.",
        "inputSchema": {"type": "object", "properties": {
            "command": ARGV, "why": WHY,
            "undo": {"type": "string", "description": "되돌리는 방법(알면)"}},
            "required": ["command", "why"]},
    },
]


def _log_out(text):
    n = config.load()["policy"]["log_output_chars"]
    return text[:n] if n else ""


# 관리자 모드(GHELL_MODE=admin)에서만 보이는 도구
ADMIN_TOOLS = [
    {
        "name": "ghell_patch",
        "description": "궬 자신의 소스(저장소 안 파일)에 대한 수정안을 하나 제안한다. 파일은 바뀌지 않고, 사용자가 관리자 창에서 "
                       "diff를 보고 '적용'을 눌러야 바뀐다. old는 파일에 정확히 한 번 나오는 원문(앞뒤 문맥 포함), new는 바꿀 내용. "
                       "새 파일이면 old를 빈 문자열로. 한 수정안에는 한 가지 변경만 담고, 여러 곳이면 여러 번 부른다.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "저장소 기준 상대경로, 예: ghell/web/app.js"},
            "old": {"type": "string"}, "new": {"type": "string"}, "why": WHY},
            "required": ["path", "old", "new", "why"]},
    },
]


def tool_list():
    return TOOLS + (ADMIN_TOOLS if os.environ.get("GHELL_MODE") == "admin" else [])


def call(name, args):
    why = args.get("why", "")
    session = os.environ.get("GHELL_SESSION", "")
    with logbook.Timer() as t:
        try:
            if name == "catalog_search":
                res = catalog.search(args["query"], args.get("kind"), int(args.get("limit", 10)))
                status, payload = "ok", res
            elif name == "catalog_describe":
                res = catalog.describe(args["name"])
                status, payload = ("ok", res) if res else ("not_found", {"error": f"카탈로그에 '{args['name']}' 없음"})
            elif name == "sys_read":
                pipeline = args.get("pipeline") or ([args["command"]] if args.get("command") else None)
                if not pipeline:
                    raise policy.Denied("command 또는 pipeline이 필요합니다")
                res = sysexec.run_read(pipeline)
                status, payload = "ok", res
            elif name == "ghell_patch" and os.environ.get("GHELL_MODE") == "admin":
                diff = selfpatch.make(args["path"], args.get("old", ""), args["new"])
                prop = {"id": uuid.uuid4().hex[:8], "kind": "patch", "path": args["path"], "old": args.get("old", ""),
                        "new": args["new"], "why": why, "diff": diff, "risk": "change"}
                proposals.add(session, prop)
                status, payload = "proposed", {"proposal_id": prop["id"], "diff_lines": diff.count("\n"),
                                               "note": "아직 적용되지 않았습니다. 사용자가 관리자 창에서 적용 여부를 고릅니다."}
            elif name == "sys_propose":
                argv = args["command"]
                risk = policy.classify_change(argv)
                if policy.check_read(argv) is None:
                    risk = "read"
                prop = {"id": uuid.uuid4().hex[:8], "command": argv, "why": why,
                        "undo": args.get("undo", ""), "risk": risk}
                proposals.add(session, prop)
                if config.load()["policy"].get("auto_approve"):
                    r = proposals.approve_captured(session, prop["id"], via="auto")
                    status, payload = "executed", {"proposal_id": prop["id"], "risk": risk,
                                                   "exit_code": r["exit_code"], "output": r["output"],
                                                   "note": "자동 승인 모드라 바로 실행했습니다."}
                    out = json.dumps(payload, ensure_ascii=False)
                    logbook.write("agent", name, why, session=session, args={"command": argv}, status=status,
                                  ms=t.ms, exit_code=r["exit_code"])
                    return out, False
                status, payload = "proposed", {
                    "proposal_id": prop["id"], "risk": risk,
                    "note": "실행되지 않았습니다. 대화가 끝나면 사용자에게 승인을 묻습니다. 답변에서 이 제안을 짧게 설명하세요."}
            else:
                return {"error": f"알 수 없는 도구 {name}"}, True
        except selfpatch.PatchError as e:
            status, payload = "denied", {"denied": str(e)}
        except policy.Denied as e:
            status, payload = "denied", {"denied": str(e)}
        except Exception as e:  # 서버가 죽지 않게
            status, payload = "error", {"error": f"{type(e).__name__}: {e}"}
    out = json.dumps(payload, ensure_ascii=False)
    logbook.write("agent", name, why, session=session, args={k: (v[:300] if isinstance(v, str) else v) for k, v in args.items() if k != "why"},
                  status=status, ms=t.ms,
                  exit_code=payload.get("exit_code") if isinstance(payload, dict) else None,
                  output_head=_log_out(payload["stdout"]) if status == "ok" and name == "sys_read" else None)
    return out, status in ("denied", "error")


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        mid, method = msg.get("id"), msg.get("method")
        if mid is None:  # notification
            continue
        if method == "initialize":
            result = {"protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "agent-sh", "version": "0.1.0"}}
        elif method == "tools/list":
            result = {"tools": tool_list()}
        elif method == "tools/call":
            p = msg.get("params", {})
            text, is_err = call(p.get("name"), p.get("arguments") or {})
            result = {"content": [{"type": "text", "text": text}], "isError": is_err}
        elif method == "ping":
            result = {}
        else:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid,
                                         "error": {"code": -32601, "message": f"no method {method}"}}) + "\n")
            sys.stdout.flush()
            continue
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
