"""5층 GUI: 크롬OS처럼 크로미움 창 하나를 바탕화면으로 쓰는 로컬 웹 서버(표준 라이브러리만).

- 127.0.0.1에만 열린다. 실행할 때마다 임의 토큰을 만들고, 모든 /api 요청은 X-Ghell-Token 헤더가
  맞아야 한다(다른 웹사이트가 브라우저를 통해 이 서버를 부르는 것을 막음).
- 질문은 SSE로 단계(도구 호출)와 답을 흘려보낸다.
- 시스템 상태 창은 모델을 거치지 않고 조회 명령을 직접 돌린다(토큰을 쓰지 않음).
"""

import json
import re
import secrets
import shutil
import subprocess
import threading
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import auth, brain, catalog, config, logbook, policy, proposals, selfpatch, sysexec

STATIC = Path(__file__).resolve().parent / "web"
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}

STATUS_CMDS = {
    "disk": [["df", "-h", "-x", "tmpfs", "-x", "devtmpfs", "-x", "efivarfs", "--output=source,target,size,used,avail,pcent"]],
    "memory": [["free", "-h"]],
    "uptime": [["uptime", "-p"]],
    "failed": [["systemctl", "list-units", "--failed", "--no-legend", "--plain"]],
    "load": [["uptime"]],
}


def _chats_file():
    return config.data_dir() / "admin_chats.json"


def _load_chats():
    try:
        d = json.loads(_chats_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_chats():
    try:
        _chats_file().write_text(json.dumps(_admin_chats, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


_admin_chats = _load_chats()  # 궬 세션 -> claude 세션 uuid(관리자 대화를 이어 가기 위함). 재시작해도 파일에서 복원


def _new_session():
    return datetime.now().strftime("%H%M%S-") + uuid.uuid4().hex[:4]


# 대화 목록(제목·시각). 내용은 실행 기록에서 복원하므로 여기엔 목록용 메타만 둔다.
_idx_lock = threading.Lock()


def _index_file():
    return config.data_dir() / "chat_index.json"


def _read_index():
    try:
        d = json.loads(_index_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _touch_chat(session, question, admin):
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with _idx_lock:
        idx = _read_index()
        e = idx.setdefault(session, {"mode": "admin" if admin else "chat", "title": question[:60]})
        e["ts"] = now
        try:
            _index_file().write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def list_chats(admin, n=30):
    mode = "admin" if admin else "chat"
    rows = [{"session": k, **v} for k, v in _read_index().items() if isinstance(v, dict) and v.get("mode") == mode]
    return sorted(rows, key=lambda r: r.get("ts", ""), reverse=True)[:n]


_IMG_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def _clean_images(raw):
    """화면에서 온 첨부 이미지를 검사한다: 종류 4가지, 최대 4장, base64 문자만, 한 장 약 6MB까지."""
    out = []
    for i in (raw if isinstance(raw, list) else [])[:4]:
        if (isinstance(i, dict) and i.get("media_type") in _IMG_TYPES and isinstance(i.get("data"), str)
                and 0 < len(i["data"]) < 8_000_000 and re.fullmatch(r"[A-Za-z0-9+/=]+", i["data"])):
            out.append({"media_type": i["media_type"], "data": i["data"]})
    return out


def branch_chat(session):
    """대화를 갈라 새 대화를 만든다. 기록을 복사하고, 새 대화의 첫 질문 때 claude 세션을 fork 한다."""
    cs = _admin_chats.get(session)
    e = _read_index().get(session)
    if not cs or not isinstance(e, dict):
        return None
    new = _new_session()
    skip = {"ts", "session", "actor", "action", "why", "total_cost_usd", "branched"}
    for r in logbook.read(None, session):
        logbook.write(r.get("actor", "ghell"), r.get("action", ""), r.get("why", ""), session=new,
                      branched=True, **{k: v for k, v in r.items() if k not in skip})
    title = ("↳ " + e.get("title", ""))[:60]
    with _idx_lock:
        idx = _read_index()
        idx[new] = {"mode": e.get("mode", "chat"), "title": title,
                    "ts": datetime.now().astimezone().isoformat(timespec="seconds")}
        try:
            _index_file().write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    _admin_chats["fork:" + new] = cs
    _save_chats()
    return {"session": new, "title": title}


def doctor():
    """/doctor: 궬이 의존하는 것들이 제자리에 있는지 점검한다."""
    out = []

    def chk(name, ok, detail):
        out.append({"name": name, "ok": bool(ok), "detail": str(detail)})

    cfg = config.load()
    try:
        v = subprocess.run([cfg["brain"]["command"], "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
        chk("claude", v, v or "실행했지만 버전을 못 읽었습니다")
    except (OSError, subprocess.TimeoutExpired) as e:
        chk("claude", False, e)
    rea = shutil.which(str(config.expand(cfg["paths"]["rea_bin"])))
    chk("rea", rea, rea or "PATH에 없습니다")
    n = (catalog.stats() or {}).get("tools", 0)
    chk("카탈로그", n, f"{n}개" if n else "비어 있습니다(ghell catalog 로 만드세요)")
    chk("데이터 폴더", config.data_dir().exists(), config.data_dir())
    chk("ffmpeg(음성 인식)", shutil.which("ffmpeg"), shutil.which("ffmpeg") or "없음")
    return out


def rename_chat(session, title):
    with _idx_lock:
        idx = _read_index()
        e = idx.get(session)
        if not isinstance(e, dict):
            return None
        e["title"] = title.strip()[:60] or e.get("title", "")
        try:
            _index_file().write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        return {"session": session, "title": e["title"]}


# 답하는 중인 두뇌 프로세스(세션별). 화면의 '중단'이 여기에 SIGTERM을 보낸다.
_running = {}
_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,63}")


def _brain_events(session, emit):
    def on_event(kind, data):
        if kind == "proc":
            if data is None:
                _running.pop(session, None)
            else:
                _running[session] = data
        else:
            emit(kind, data)
    return on_event


class Handler(BaseHTTPRequestHandler):
    server_version = "ghell/0.1"
    token = ""

    def log_message(self, *a):
        pass

    # ---------- 공통 ----------
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _json(self):
        try:
            return json.loads(self._body() or b"{}")
        except ValueError:
            return {}

    def _authed(self):
        if self.token and secrets.compare_digest(self.headers.get("X-Ghell-Token", ""), self.token):
            return True
        return self._remote_user() is not None

    def _remote_user(self):
        """tailscale serve를 거쳐 들어온 허용 계정이면 그 계정 이름, 아니면 None.

        tailscale serve는 127.0.0.1로 프록시하면서 접속 기기의 tailnet 계정을 Tailscale-User-Login에 넣는다.
        서버가 127.0.0.1에만 열려 있어 이 헤더를 보낼 수 있는 건 tailscale serve(또는 이 기기 안 프로세스)뿐이다.
        """
        login = self.headers.get("Tailscale-User-Login", "")
        allowed = config.load()["gui"].get("remote_logins") or []
        if login and login in allowed and self.client_address[0] in ("127.0.0.1", "::1"):
            return login
        return None

    def _is_admin(self):
        return auth.valid(self.headers.get("X-Ghell-Admin", ""))

    def _via(self):
        u = self._remote_user()
        return f"remote:{u}" if u else "web"

    # ---------- 라우팅 ----------
    def do_GET(self):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._static(u.path)
        if not self._authed():
            return self._send(403, {"error": "토큰이 맞지 않습니다. ghell gui 로 다시 여세요"})
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/api/status":
            return self._send(200, self._status())
        if u.path == "/api/log":
            return self._send(200, logbook.read(q.get("day"), q.get("session"))[-int(q.get("n", 80)):])
        if u.path == "/api/usage":
            return self._send(200, {**logbook.usage_today(), "limits": brain.load_limits()})
        if u.path == "/api/catalog/search":
            return self._send(200, catalog.search(q.get("q", ""), q.get("kind") or None, int(q.get("n", 20))))
        if u.path == "/api/catalog/show":
            return self._send(200, catalog.describe(q.get("name", "")) or {"error": "없음"})
        if u.path == "/api/catalog/stats":
            s = catalog.stats()
            s.pop("focus_names", None)
            return self._send(200, s)
        if u.path == "/api/admin/whoami":
            return self._send(200, {"user": auth.system_user(), "admin": self._is_admin()})
        if u.path.startswith("/api/admin/"):
            if not self._is_admin():
                return self._send(401, {"error": "관리자 잠금이 풀려 있지 않습니다"})
            if u.path == "/api/admin/files":
                return self._send(200, selfpatch.list_files(q.get("q", "")))
            if u.path == "/api/admin/status":
                return self._send(200, selfpatch.status())
            return self._send(404, {"error": "없는 경로"})
        if u.path == "/api/doctor":
            return self._send(200, doctor())
        if u.path == "/api/chats":
            admin = q.get("mode") == "admin"
            if admin and not self._is_admin():
                return self._send(401, {"error": "관리자 잠금이 풀려 있지 않습니다"})
            return self._send(200, list_chats(admin))
        if u.path == "/api/proposals":
            return self._send(200, proposals.load(q.get("session", "")))
        if u.path == "/api/config":
            v = config.load()["voice"]
            return self._send(200, {"user": config.load()["user"]["name"], "stt": v["stt"], "tts": v["tts"],
                                    "remote": self._remote_user()})
        return self._send(404, {"error": "없는 경로"})

    def do_POST(self):
        u = urlparse(self.path)
        if not self._authed():
            return self._send(403, {"error": "토큰이 맞지 않습니다"})
        if u.path == "/api/ask":
            return self._ask(self._json())
        if u.path == "/api/chats/branch":
            d = self._json()
            e = _read_index().get(d.get("session", ""))
            if isinstance(e, dict) and e.get("mode") == "admin" and not self._is_admin():
                return self._send(401, {"error": "관리자 대화는 잠금을 풀어야 갈라 낼 수 있습니다"})
            r = branch_chat(d.get("session", ""))
            return self._send(200 if r else 404, r or {"error": "갈라 낼 대화가 없습니다. 먼저 질문을 한 번 하세요"})
        if u.path == "/api/chats/rename":
            d = self._json()
            e = _read_index().get(d.get("session", ""))
            if isinstance(e, dict) and e.get("mode") == "admin" and not self._is_admin():
                return self._send(401, {"error": "관리자 대화는 잠금을 풀어야 바꿀 수 있습니다"})
            r = rename_chat(d.get("session", ""), str(d.get("title") or ""))
            return self._send(200 if r else 404, r or {"error": "대화를 찾을 수 없습니다"})
        if u.path == "/api/cancel":
            p = _running.get(self._json().get("session", ""))
            if p:
                p.terminate()
            return self._send(200, {"cancelled": bool(p)})
        if u.path == "/api/admin/login":
            tok, why = auth.login(self._json().get("password", ""))
            logbook.write("user", "admin_login", "", session="admin", ok=bool(tok), via=self._via())
            return self._send(200 if tok else 401, {"token": tok, "user": auth.system_user()} if tok else {"error": why})
        if u.path.startswith("/api/admin/"):
            if not self._is_admin():
                return self._send(401, {"error": "관리자 잠금이 풀려 있지 않습니다"})
            d = self._json() if u.path != "/api/admin/ask" else None
            if u.path == "/api/admin/ask":
                return self._ask(self._json(), admin=True)
            if u.path == "/api/admin/commit_message":
                return self._send(200, selfpatch.suggest_message())
            if u.path == "/api/admin/apply_all":
                return self._send(200, selfpatch.apply_all(d.get("session", ""), via=self._via()))
            if u.path == "/api/admin/commit":
                return self._send(200, selfpatch.commit(d.get("message", "")))
            if u.path == "/api/admin/revert":
                return self._send(200, selfpatch.revert())
            if u.path == "/api/admin/logout":
                auth.logout(self.headers.get("X-Ghell-Admin", ""))
                return self._send(200, {"ok": True})
            if u.path == "/api/admin/restart":
                self._send(200, {"ok": True})
                logbook.write("user", "restart", "", session="admin", via=self._via())
                threading.Timer(0.5, _restart).start()
                return
            return self._send(404, {"error": "없는 경로"})
        if u.path.startswith("/api/proposals/"):
            parts = u.path.split("/")  # /api/proposals/<id>/<approve|reject>
            if len(parts) == 5:
                d = self._json()
                pr = proposals.get(d.get("session", ""), parts[3])
                if pr and pr.get("kind") == "patch" and not self._is_admin():
                    return self._send(401, {"error": "궬 수정안은 관리자만 적용할 수 있습니다"})
                if parts[4] == "approve" and pr and pr.get("kind") == "patch":
                    r = selfpatch.apply(d.get("session", ""), parts[3], via=self._via())
                elif parts[4] == "approve":
                    r = proposals.approve_captured(d.get("session", ""), parts[3], via=self._via())
                elif parts[4] == "reject":
                    r = proposals.reject(d.get("session", ""), parts[3])
                else:
                    r = None
                return self._send(200 if r else 404, r or {"error": "제안을 찾을 수 없습니다"})
        if u.path == "/api/stt":
            return self._stt()
        if u.path == "/api/tts":
            return self._tts(self._json())
        return self._send(404, {"error": "없는 경로"})

    # ---------- 정적 파일 ----------
    def _static(self, path):
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (STATIC / name).resolve()
        if STATIC not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

    # ---------- 기능 ----------
    def _status(self):
        out = {}
        for k, pl in STATUS_CMDS.items():
            try:
                out[k] = sysexec.run_read(pl)["stdout"].strip()
            except policy.Denied as e:
                out[k] = f"(볼 수 없음: {e})"
        logbook.write("ghell", "status", "시스템 창 새로고침", session="gui")
        return out

    def _ask(self, d, admin=False):
        question = (d.get("question") or "").strip()
        if not question:
            return self._send(400, {"error": "질문이 비어 있습니다"})
        session = d.get("session") or _new_session()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        lock = threading.Lock()

        def emit(event, data):
            with lock:
                try:
                    self.wfile.write(f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode())
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass

        emit("session", {"session": session})
        logbook.write("user", "admin_ask" if admin else "ask", "", session=session, question=question, via=self._via())
        _touch_chat(session, question, admin)
        try:
            cs = _admin_chats.get(session)  # 일반 대화도 관리자 대화처럼 claude 세션을 이어 간다
            fork_src = None if cs else _admin_chats.get("fork:" + session)  # /branch 로 갈라진 대화의 첫 질문
            btw = bool(d.get("btw")) and bool(cs)  # 곁질문: 본 대화를 복사해서 묻고, 본 대화는 그대로 둔다
            kw = {"claude_session": cs or fork_src or str(uuid.uuid4()), "resume": bool(cs or fork_src),
                  "fork": bool(fork_src or btw)}
            if admin:
                kw["admin"] = True
            images = _clean_images(d.get("images"))
            if images:
                kw["images"] = images
            model = d.get("model") if _MODEL_RE.fullmatch(str(d.get("model") or "")) else None
            effort = d.get("effort") if d.get("effort") in ("low", "medium", "high", "xhigh", "max") else None
            answer, info = brain.ask(question, session, voice=bool(d.get("voice")), model=model, effort=effort,
                                     on_event=_brain_events(session, emit), **kw)
            if not btw:  # 곁질문은 본 대화의 claude 세션을 바꾸지 않는다
                _admin_chats[session] = (info.get("claude_session_id") if fork_src else None) or kw["claude_session"]
                _admin_chats.pop("fork:" + session, None)
                _save_chats()
            logbook.write("agent", "answer", "", session=session, answer=answer, **info)
            emit("answer", {"text": answer, "info": info})
            emit("proposals", proposals.load(session))
        except Exception as e:
            logbook.write("ghell", "error", "", session=session, error=str(e))
            emit("error", {"error": str(e)})
        emit("done", {})

    def _stt(self):
        from . import voice
        raw = self._body()
        src = voice._tmp(".webm")
        src.write_bytes(raw)
        wav = voice._tmp(".wav")
        try:
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-ar", "16000", "-ac", "1",
                            "-sample_fmt", "s16", str(wav)], check=True)
            text = voice.transcribe(wav)
            logbook.write("ghell", "stt", "", session="gui", chars=len(text))
            self._send(200, {"text": text})
        except Exception as e:
            self._send(500, {"error": f"음성 인식 실패: {e}"})
        finally:
            src.unlink(missing_ok=True)
            wav.unlink(missing_ok=True)

    def _tts(self, d):
        from . import voice
        try:
            files = voice.synthesize(d.get("text", ""))
        except Exception as e:
            return self._send(500, {"error": f"음성 합성 실패: {e}"})
        if not files:
            return self._send(204, b"", "text/plain")
        f = files[0]
        data = f.read_bytes()
        for x in files:
            x.unlink(missing_ok=True)
        self._send(200, data, "audio/wav" if f.suffix == ".wav" else "audio/mpeg")


def _restart():
    """궬 서버 다시 시작: systemd 사용자 서비스면 systemctl로, 아니면 같은 명령으로 자기 자신을 다시 실행."""
    import os
    import sys
    if os.environ.get("INVOCATION_ID"):
        subprocess.Popen(["systemctl", "--user", "restart", "ghell-gui.service"], start_new_session=True)
    else:
        _state_file().unlink(missing_ok=True)
        os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])


def _state_file():
    return config.data_dir() / "run" / "gui.json"


def _alive(state):
    import urllib.request
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{state['port']}/api/config",
                                     headers={"X-Ghell-Token": state["token"]})
        urllib.request.urlopen(req, timeout=1)
        return True
    except Exception:
        return False


def find_browser():
    for b in config.load()["gui"]["browsers"]:
        p = shutil.which(str(config.expand(b)))
        if p:
            return p
    return None


def open_browser(url, kiosk=False):
    b = find_browser()
    if not b:
        print(f"크로미움 계열 브라우저를 찾지 못했습니다. 직접 여세요: {url}")
        return
    profile = config.data_dir() / "browser"
    # 궬 전용 프로필이라 마이크 허용 창을 띄우지 않고 바로 허용한다.
    argv = [b, f"--user-data-dir={profile}", "--use-fake-ui-for-media-stream", "--no-first-run",
            "--no-default-browser-check", "--kiosk" if kiosk else "--start-maximized", f"--app={url}"]
    subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def serve(port=None, open_window=True, kiosk=False):
    g = config.load()["gui"]
    state_file = _state_file()
    state_file.parent.mkdir(exist_ok=True)
    if state_file.exists():
        st = json.loads(state_file.read_text())
        if _alive(st):
            url = f"http://127.0.0.1:{st['port']}/#t={st['token']}"
            print(f"이미 실행 중입니다: {url}")
            if open_window:
                open_browser(url, kiosk)
            return 0
    token = secrets.token_urlsafe(24)
    Handler.token = token
    httpd = ThreadingHTTPServer(("127.0.0.1", port or g["port"]), Handler)
    port = httpd.server_address[1]
    state_file.write_text(json.dumps({"port": port, "token": token}))
    state_file.chmod(0o600)
    url = f"http://127.0.0.1:{port}/#t={token}"
    print(f"궬 화면: {url}")
    logbook.write("ghell", "gui_start", "", session="gui", port=port)
    if open_window:
        open_browser(url, kiosk)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        state_file.unlink(missing_ok=True)
    return 0
