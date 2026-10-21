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

from . import catalog, config, logbook, policy, sysexec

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


def _proposals_file(session):
    d = config.data_dir() / "proposals"
    d.mkdir(exist_ok=True)
    return d / f"{session or 'default'}.jsonl"


def _log_out(text):
    n = config.load()["policy"]["log_output_chars"]
    return text[:n] if n else ""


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
            elif name == "sys_propose":
                argv = args["command"]
                risk = policy.classify_change(argv)
                if policy.check_read(argv) is None:
                    risk = "read"
                prop = {"id": uuid.uuid4().hex[:8], "command": argv, "why": why,
                        "undo": args.get("undo", ""), "risk": risk}
                with open(_proposals_file(session), "a", encoding="utf-8") as f:
                    f.write(json.dumps(prop, ensure_ascii=False) + "\n")
                status, payload = "proposed", {
                    "proposal_id": prop["id"], "risk": risk,
                    "note": "실행되지 않았습니다. 대화가 끝나면 사용자에게 승인을 묻습니다. 답변에서 이 제안을 짧게 설명하세요."}
            else:
                return {"error": f"알 수 없는 도구 {name}"}, True
        except policy.Denied as e:
            status, payload = "denied", {"denied": str(e)}
        except Exception as e:  # 서버가 죽지 않게
            status, payload = "error", {"error": f"{type(e).__name__}: {e}"}
    out = json.dumps(payload, ensure_ascii=False)
    logbook.write("agent", name, why, session=session, args={k: v for k, v in args.items() if k != "why"},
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
            result = {"tools": TOOLS}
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
