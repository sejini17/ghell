"""진입점: `ask "질문"`과 `ghell <명령>`."""

import argparse
import json
import shutil
import sys
import uuid
from datetime import datetime

from . import brain, catalog, config, logbook, mcp_server, proposals, sysexec

DIM, BOLD, YEL, RED, RST = "\033[2m", "\033[1m", "\033[33m", "\033[31m", "\033[0m"
if not sys.stdout.isatty():
    DIM = BOLD = YEL = RED = RST = ""

RISK_KO = {"read": "조회", "change": "변경", "privileged": "관리자 권한", "destructive": "삭제/파괴적",
           "network": "네트워크", "unknown": "미분류"}


def _step(name, inp):
    if name == "sys_read":
        pl = inp.get("pipeline") or [inp.get("command") or []]
        cmd = " | ".join(" ".join(s) for s in pl)
    elif name == "sys_propose":
        cmd = "제안: " + " ".join(inp.get("command", []))
    else:
        cmd = inp.get("query") or inp.get("name") or ""
    why = inp.get("why", "")
    print(f"{DIM}  ▸ {name}: {cmd}{'  — ' + why if why else ''}{RST}", file=sys.stderr, flush=True)


def _review_proposals(session):
    props = proposals.load(session)
    if not props:
        return
    print(f"\n{BOLD}승인이 필요한 변경 {len(props)}건{RST}")
    for p in props:
        risk = p["risk"]
        color = RED if risk in ("destructive", "privileged") else YEL
        print(f"\n  {color}[{RISK_KO.get(risk, risk)}]{RST} {BOLD}{' '.join(p['command'])}{RST}")
        print(f"    이유: {p['why']}")
        if p.get("undo"):
            print(f"    되돌리기: {p['undo']}")
        if not sys.stdin.isatty():
            print("    (터미널이 아니라 승인을 받을 수 없어 건너뜀)")
            logbook.write("ghell", "skip", "비대화형", session=session, proposal=p)
            proposals.remove(session, p["id"])
            continue
        if risk == "destructive":
            ans = input("    되돌리기 어려운 명령입니다. 실행하려면 yes 를 입력하세요: ").strip()
            ok = ans == "yes"
        else:
            ans = input("    실행할까요? [y/N] ").strip().lower()
            ok = ans in ("y", "yes", "ㅇ", "네", "예")
        if not ok:
            proposals.reject(session, p["id"])
            print("    거절함")
            continue
        logbook.write("user", "approve", "", session=session, proposal=p)
        with logbook.Timer() as t:
            code = sysexec.run_approved(p["command"])
        logbook.write("ghell", "execute", p["why"], session=session, command=p["command"],
                      exit_code=code, ms=t.ms)
        proposals.remove(session, p["id"])
        print(f"    {'완료' if code == 0 else f'실패(exit {code})'}")


def run_ask(question, voice_out=False, quiet=False, session=None):
    session = session or datetime.now().strftime("%H%M%S-") + uuid.uuid4().hex[:4]
    logbook.write("user", "ask", "", session=session, question=question)
    try:
        answer, info = brain.ask(question, session, voice=voice_out,
                                 on_step=None if quiet else _step)
    except RuntimeError as e:
        logbook.write("ghell", "error", "", session=session, error=str(e))
        print(f"{RED}{e}{RST}", file=sys.stderr)
        return 1
    logbook.write("agent", "answer", "", session=session, answer=answer, **info)
    print(answer)
    if voice_out:
        try:
            from . import voice
            voice.say(answer)
        except Exception as e:
            print(f"{RED}음성 출력 실패: {e}{RST}", file=sys.stderr)
    _review_proposals(session)
    return 0


def _listen_once():
    from . import voice
    print(f"{BOLD}🎤 말씀하세요. 끝나면 Enter{RST}", file=sys.stderr, flush=True)
    wav = voice.record()
    try:
        text = voice.transcribe(wav)
    finally:
        wav.unlink(missing_ok=True)
    print(f"{DIM}  들은 말: {text or '(인식 못 함)'}{RST}", file=sys.stderr)
    return text


def ask_main(argv=None):
    ap = argparse.ArgumentParser(prog="ask", description="궬에게 묻기. 조회는 바로, 변경은 승인 후 실행")
    ap.add_argument("question", nargs="*", help="질문(없으면 -v로 말하기)")
    ap.add_argument("-v", "--voice", action="store_true", help="말로 묻고 음성으로 답 듣기")
    ap.add_argument("-s", "--say", action="store_true", help="글로 묻고 답을 음성으로 듣기")
    ap.add_argument("-q", "--quiet", action="store_true", help="도구 호출 과정 숨기기")
    a = ap.parse_args(argv)
    q = " ".join(a.question).strip()
    if a.voice and not q:
        q = _listen_once()
        if not q:
            return 1
    if not q:
        ap.print_help()
        return 2
    return run_ask(q, voice_out=a.voice or a.say, quiet=a.quiet)


def cmd_listen(a):
    """음성 대화 루프. '그만'이나 '종료'라고 하거나 Ctrl+C로 끝낸다."""
    from . import voice
    session = datetime.now().strftime("%H%M%S-") + uuid.uuid4().hex[:4]
    voice.say("궬입니다. 무엇을 도와드릴까요?")
    while True:
        try:
            q = _listen_once()
        except KeyboardInterrupt:
            break
        if not q:
            continue
        if q.strip().rstrip(".") in ("그만", "종료", "끝", "그만해"):
            voice.say("종료합니다.")
            break
        run_ask(q, voice_out=True, quiet=a.quiet, session=session)
    return 0


def cmd_catalog(a):
    if a.action == "build":
        s = catalog.build(progress=lambda m: print(f"{DIM}{m}{RST}", file=sys.stderr))
        logbook.write("ghell", "catalog_build", "", stats={k: v for k, v in s.items() if k != "focus_names"})
        print(f"카탈로그 {s['tools']}개 항목(실행 파일 {s['binaries']}, 서비스 {s['services']}), "
              f"상세 {s['focus']}개 중 man {s['with_man']}개, rea {s['with_rea']}개")
    elif a.action == "search":
        for r in catalog.search(" ".join(a.args), limit=a.limit):
            print(f"{r['name']:28} [{RISK_KO.get(r['risk'], r['risk'])}] {r['summary'][:80]}")
    elif a.action == "show":
        d = catalog.describe(a.args[0]) if a.args else None
        print(json.dumps(d, ensure_ascii=False, indent=2) if d else "없음")
    elif a.action == "stats":
        s = catalog.stats()
        s.pop("focus_names", None)
        print(json.dumps(s, ensure_ascii=False, indent=2))
    return 0


def cmd_log(a):
    rows = logbook.read(a.day, a.session)[-a.n:]
    for r in rows:
        t = r["ts"][11:19]
        extra = r.get("question") or r.get("answer") or ""
        if r["action"] == "sys_read":
            a_ = r.get("args", {})
            pl = a_.get("pipeline") or [a_.get("command") or []]
            extra = " | ".join(" ".join(s) for s in pl)
        elif r["action"] == "sys_propose":
            extra = " ".join(r.get("args", {}).get("command", []))
        elif r["action"] in ("catalog_search", "catalog_describe"):
            extra = json.dumps(r.get("args", {}), ensure_ascii=False)
        elif r.get("proposal"):
            extra = " ".join(r["proposal"]["command"])
        elif r.get("command"):
            extra = " ".join(r["command"])
        status = r.get("status") or ""
        print(f"{t} {r['session'][:11]:11} {r['actor']:5} {r['action']:16} {status:8} "
              f"{extra[:90].replace(chr(10), ' ')}{DIM}{'  — ' + r['why'] if r.get('why') else ''}{RST}")
    return 0


def cmd_voice_test(a):
    from . import voice
    text = "궬 음성 테스트입니다. 디스크 사용량을 알려 줘."
    files = voice.synthesize(text)
    print(f"합성: {len(files)}개 조각, {sum(f.stat().st_size for f in files)}바이트")
    # 합성한 소리를 다시 인식시켜 왕복 확인(마이크 없이)
    wav = files[0]
    heard = voice.transcribe(wav)
    print(f"인식: {heard}")
    if a.play:
        voice.play(files)
    else:
        for f in files:
            f.unlink(missing_ok=True)
    return 0 if heard else 1


def cmd_doctor(a):
    cfg = config.load()
    checks = {
        "설정 파일": str(config.config_path()) + ("" if config.config_path().exists() else " (없음, 기본값 사용)"),
        "데이터 폴더": str(config.data_dir()),
        "두뇌": shutil.which(cfg["brain"]["command"]) or "없음",
        "rea": shutil.which(str(config.expand(cfg["paths"]["rea_bin"]))) or "없음",
        "녹음": shutil.which(cfg["voice"]["record_command"][0]) or "없음",
        "재생": shutil.which(cfg["voice"]["player_command"][0]) or "없음",
        "ffmpeg": shutil.which("ffmpeg") or "없음",
        "음성 공급자": f"stt={cfg['voice']['stt']} tts={cfg['voice']['tts']}",
        "로컬 음성": ("설치됨" if (config.expand(cfg['voice']['local_venv']) / "bin" / "python").exists()
                  else "없음(scripts/install-voice.sh)"),
        "카탈로그": catalog.stats().get("built_at") or "아직 안 만듦(ghell catalog build)",
    }
    for k, v in checks.items():
        print(f"{k:10} {v}")
    return 0


def ghell_main(argv=None):
    ap = argparse.ArgumentParser(prog="ghell", description="궬(Ghell) 에이전트 쉘")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ask", help="질문하기(ask와 같음)")
    p.add_argument("rest", nargs=argparse.REMAINDER)
    p = sub.add_parser("listen", help="음성 대화 모드")
    p.add_argument("-q", "--quiet", action="store_true")
    p = sub.add_parser("catalog", help="도구 카탈로그")
    p.add_argument("action", choices=["build", "search", "show", "stats"])
    p.add_argument("args", nargs="*")
    p.add_argument("-n", "--limit", type=int, default=15)
    p = sub.add_parser("log", help="실행 로그 보기")
    p.add_argument("--day", help="YYYY-MM-DD(기본 오늘)")
    p.add_argument("--session")
    p.add_argument("-n", type=int, default=40)
    p = sub.add_parser("voice-test", help="음성 합성→인식 왕복 확인")
    p.add_argument("--play", action="store_true", help="스피커로도 재생")
    sub.add_parser("doctor", help="구성 점검")
    p = sub.add_parser("gui", help="크롬OS 같은 웹 화면 열기")
    p.add_argument("--kiosk", action="store_true", help="전체 화면(키오스크)으로")
    p.add_argument("--no-browser", action="store_true", help="서버만 띄우기")
    p.add_argument("--port", type=int)
    sub.add_parser("mcp", help="agent-sh MCP 서버 실행(stdio)")
    a = ap.parse_args(argv)
    if a.cmd == "ask":
        return ask_main(a.rest)
    if a.cmd == "gui":
        from . import web
        return web.serve(a.port, not a.no_browser, a.kiosk)
    if a.cmd == "mcp":
        return mcp_server.main()
    return {"listen": cmd_listen, "catalog": cmd_catalog, "log": cmd_log,
            "voice-test": cmd_voice_test, "doctor": cmd_doctor}[a.cmd](a)
