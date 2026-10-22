"""3층 도구 카탈로그: "이 기기에서 무엇을 할 수 있나".

수집 출처
1. pacman -Qi / -Ql : 패키지 설명과 /usr/bin 실행 파일의 소유 패키지
2. whatis, man     : 한 줄 요약과 사용법(SYNOPSIS/OPTIONS 앞부분)
3. systemctl       : 시스템·사용자 서비스 목록과 설명
4. rea             : man 페이지가 없는 바이너리를 실행하지 않고 정적으로 읽어 옵션 후보 문자열을 뽑음

--help는 일부 프로그램이 무시하고 실제 동작을 해버릴 수 있어 쓰지 않는다(rea가 그 대신이다).
"""

import json
import os
import re
import sqlite3
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import config, policy

# 자주 쓰는 프로그램 기본 목록(설치된 것만 들어간다). 셸 기록 상위 명령이 여기에 더해진다.
CORE = """
ls cat less head tail grep rg find fd du df free top htop btop ps kill pkill pgrep
systemctl journalctl systemd-analyze loginctl hostnamectl timedatectl coredumpctl
ip ss ping curl wget nmcli dig ssh scp rsync
pacman paru yay makepkg checkupdates expac pactree
tar zstd gzip xz unzip 7z cp mv rm mkdir ln chmod chown stat file wc sort uniq cut
git docker podman python3 node npm go make gcc
lsblk findmnt mount umount btrfs snapper sensors lscpu lspci lsusb nvidia-smi dmesg
ffmpeg mpv yt-dlp pw-record pactl wpctl sudo tmux vim nano code
""".split()

# 한국어 질문에서도 찾히도록 주요 도구에 붙이는 검색어(설명은 영어라 FTS만으로는 안 걸림).
KO_TAGS = {
    "df": "디스크 용량 남은공간 disk space free 파티션",
    "du": "디스크 용량 폴더크기 disk usage 큰파일 어디가 찼",
    "free": "메모리 램 memory ram swap 스왑",
    "top": "cpu 메모리 프로세스 부하 느림 load",
    "ps": "프로세스 실행중 process 목록",
    "systemctl": "서비스 데몬 service unit 상태 실패",
    "journalctl": "로그 에러 오류 log 부팅로그 journal",
    "systemd-analyze": "부팅 시간 느린부팅 boot time blame",
    "ip": "네트워크 아이피 주소 라우팅 network address",
    "ss": "포트 소켓 연결 listening port",
    "nmcli": "와이파이 네트워크 연결 wifi",
    "pacman": "패키지 설치 업데이트 package install update",
    "checkupdates": "업데이트 확인 update",
    "lsblk": "디스크 장치 파티션 드라이브 block device",
    "findmnt": "마운트 mount 파일시스템",
    "sensors": "온도 팬 temperature cpu온도",
    "nvidia-smi": "그래픽카드 gpu 엔비디아 vram",
    "lscpu": "cpu 프로세서 코어",
    "lspci": "pci 장치 하드웨어 그래픽",
    "lsusb": "usb 장치",
    "docker": "도커 컨테이너 container",
    "dmesg": "커널 로그 하드웨어 오류 kernel",
    "uptime": "가동시간 켜진지 부하",
    "btrfs": "스냅샷 서브볼륨 파일시스템 snapshot",
    "snapper": "스냅샷 되돌리기 롤백 snapshot rollback",
    "find": "파일찾기 검색 큰파일",
    "pw-record": "녹음 마이크 audio record",
    "wpctl": "소리 볼륨 오디오 스피커 volume audio",
    "pactl": "소리 볼륨 오디오 pulseaudio",
}

RISK_BY_NAME = {
    "destructive": set(policy.DESTRUCTIVE) | {"kill", "pkill", "killall", "umount"},
    "privileged": set(policy.PRIVILEGED),
    "network": {"curl", "wget", "ssh", "scp", "rsync", "ping", "dig", "yt-dlp"},
}


def db_path():
    return config.data_dir() / "catalog.db"


def connect():
    db = sqlite3.connect(db_path())
    db.row_factory = sqlite3.Row
    db.executescript("""
    create table if not exists tools(
        name text primary key, kind text, path text, package text, summary text,
        description text, usage text, risk text, sources text, evidence text, updated_at text);
    create virtual table if not exists tools_fts using fts5(
        name, package, summary, description, usage, tags, tokenize='unicode61');
    create table if not exists meta(key text primary key, value text);
    """)
    return db


def _run(argv, timeout=60, env=None):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                           env=env or policy.safe_env(), stdin=subprocess.DEVNULL)
        return r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _pacman_info():
    pkgs, cur, key = {}, {}, None
    for line in _run(["pacman", "-Qi"], timeout=120).splitlines():
        if not line.strip():
            if cur.get("Name"):
                pkgs[cur["Name"]] = cur
            cur, key = {}, None
            continue
        m = re.match(r"^([A-Za-z ]+?)\s*:\s(.*)$", line)
        if m and not line.startswith(" "):
            key = m.group(1).strip()
            cur[key] = m.group(2).strip()
        elif key:
            cur[key] += " " + line.strip()
    if cur.get("Name"):
        pkgs[cur["Name"]] = cur
    return pkgs


def _bin_owners():
    owners = {}
    for line in _run(["pacman", "-Ql"], timeout=120).splitlines():
        pkg, _, path = line.partition(" ")
        if path.startswith("/usr/bin/") and not path.endswith("/"):
            owners[path[len("/usr/bin/"):]] = pkg
    return owners


def _history_top(n):
    files = config.load()["paths"]["history_files"]
    c = Counter()
    for f in files:
        p = config.expand(f)
        if not p.exists():
            continue
        for line in p.read_text(errors="replace").splitlines():
            line = re.sub(r"^: \d+:\d+;", "", line).strip()  # zsh extended history
            if not line:
                continue
            word = line.split()[0]
            if word in ("sudo", "doas") and len(line.split()) > 1:
                word = line.split()[1]
            c[os.path.basename(word)] += 1
    # 명령 이름만 집계한다. 인자(경로, 주소 등)는 저장하지 않는다.
    return [w for w, _ in c.most_common(n * 3)]


def _whatis(names):
    out = {}
    for i in range(0, len(names), 200):
        for line in _run(["whatis", "-l", *names[i:i + 200]]).splitlines():
            m = re.match(r"^(\S+)\s+\((\d\w*)\)\s+-\s+(.*)$", line)
            if m and m.group(1) not in out and m.group(2).startswith(("1", "8")):
                out[m.group(1)] = m.group(3).strip()
    return out


def _man_usage(name):
    text = _run(["man", "-P", "cat", name], timeout=20)
    if not text:
        return ""
    text = re.sub(r".\x08", "", text)
    keep, cur, sections = [], None, {}
    for line in text.splitlines():
        if re.match(r"^[A-Z][A-Z ]+$", line):
            cur = line.strip()
            continue
        if cur:
            sections.setdefault(cur, []).append(line)
    for sec in ("SYNOPSIS", "COMMANDS", "OPTIONS", "DESCRIPTION"):
        if sec in sections:
            body = "\n".join(sections[sec]).strip()
            body = re.sub(r"\n{3,}", "\n\n", body)
            keep.append(f"[{sec}]\n{body[:2500 if sec != 'DESCRIPTION' else 800]}")
    return "\n".join(keep)[:6000]


def _is_elf(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def _rea_usage(path):
    """rea로 바이너리를 실행하지 않고 읽어 사용법·옵션처럼 보이는 문자열을 뽑는다."""
    cfg = config.load()
    rea = str(config.expand(cfg["paths"]["rea_bin"]))
    env = dict(os.environ)
    out = _run([rea, "search", path, "--pattern=(^usage:|^\\s*-{1,2}[a-z][a-z0-9-]{1,30}([ =,]|$))",
                "--mode", "regex", "--provider", cfg["catalog"]["rea_provider"], "--format", "json"],
               timeout=cfg["catalog"]["rea_timeout"], env=env)
    try:
        d = json.loads(out)
    except ValueError:
        return "", None
    hits = d.get("normalized_result") or []
    if not isinstance(hits, list):
        return "", None
    seen, lines = set(), []
    for h in hits:
        v = (h.get("value") or "").strip()
        if v and v not in seen and len(v) < 300:
            seen.add(v)
            lines.append(v)
    if not lines:
        return "", d.get("evidence_id")
    text = "[rea 정적 분석: 바이너리 안의 사용법/옵션 후보 문자열]\n" + "\n".join(lines[:80])
    return text[:5000], d.get("evidence_id")


def _risk(name):
    for risk, names in RISK_BY_NAME.items():
        if name in names:
            return risk
    if name in policy.READ_RULES:
        return "read"
    return "unknown"  # 아직 분류 안 됨: 조회 허용 목록 밖이므로 sys_read로는 실행 불가


def _services():
    out = []
    for scope in ([], ["--user"]):
        listing = _run(["systemctl", *scope, "list-units", "--all", "--type=service",
                        "--no-legend", "--plain", "--no-pager"])
        for line in listing.splitlines():
            parts = line.split(None, 4)
            if len(parts) < 4:
                continue
            unit, load, active, sub = parts[:4]
            desc = parts[4] if len(parts) > 4 else ""
            out.append({
                "name": unit, "kind": "user-service" if scope else "service",
                "summary": desc, "description": f"load={load} active={active} sub={sub}",
                "risk": "read",
                "usage": f"조회: systemctl {' '.join(scope)} status {unit} / journalctl {'--user ' if scope else ''}-u {unit} -n 50\n"
                         f"변경(승인 필요): systemctl {' '.join(scope)} restart|stop|enable|disable {unit}",
            })
    return out


def build(progress=print):
    cfg = config.load()["catalog"]
    progress("pacman 패키지 정보 수집…")
    pkgs = _pacman_info()
    owners = _bin_owners()
    names = sorted(owners)
    progress(f"/usr/bin 실행 파일 {len(names)}개, 패키지 {len(pkgs)}개")
    summaries = _whatis(names)
    focus = [n for n in dict.fromkeys(CORE + _history_top(cfg["history_top"])) if n in owners]
    focus = focus[:len(CORE) + cfg["history_top"]]
    progress(f"상세 수집 대상 {len(focus)}개(man 우선, 없으면 rea)")

    def detail(n):
        u = _man_usage(n)
        if u:
            return n, u, ["man"], None
        path = f"/usr/bin/{n}"
        if _is_elf(path):
            u, ev = _rea_usage(path)
            return n, u, ["rea"], ev
        return n, "", [], None

    with ThreadPoolExecutor(cfg["workers"]) as ex:
        details = {n: (u, s, ev) for n, u, s, ev in ex.map(detail, focus)}

    now = datetime.now().isoformat(timespec="seconds")
    db = connect()
    with db:
        db.execute("delete from tools")
        db.execute("delete from tools_fts")
        for n in names:
            pkg = owners[n]
            pdesc = pkgs.get(pkg, {}).get("Description", "")
            usage, srcs, ev = details.get(n, ("", [], None))
            row = (n, "binary", f"/usr/bin/{n}", pkg, summaries.get(n) or pdesc, pdesc, usage,
                   _risk(n), json.dumps(["pacman"] + (["whatis"] if n in summaries else []) + srcs),
                   ev, now)
            db.execute("insert or replace into tools values(?,?,?,?,?,?,?,?,?,?,?)", row)
        for s in _services():
            db.execute("insert or replace into tools values(?,?,?,?,?,?,?,?,?,?,?)",
                       (s["name"], s["kind"], "", "", s["summary"], s["description"], s["usage"],
                        s["risk"], json.dumps(["systemd"]), None, now))
        for r in db.execute("select name, package, summary, description, usage from tools").fetchall():
            db.execute("insert into tools_fts values(?,?,?,?,?,?)", (*r, KO_TAGS.get(r[0], "")))
        db.execute("insert or replace into meta values('built_at', ?)", (now,))
    stats = {
        "tools": db.execute("select count(*) from tools").fetchone()[0],
        "binaries": len(names),
        "services": db.execute("select count(*) from tools where kind like '%service'").fetchone()[0],
        "focus": len(focus),
        "with_man": sum(1 for u, s, _ in details.values() if "man" in s and u),
        "with_rea": sum(1 for u, s, _ in details.values() if "rea" in s and u),
        "focus_names": focus,
    }
    db.execute("insert or replace into meta values('stats', ?)", (json.dumps(stats),))
    db.commit()
    return stats


def _fts_query(q):
    words = re.findall(r"[\w.+-]+", q)
    return " OR ".join(f'"{w}"' for w in words) if words else None


def search(query, kind=None, limit=10):
    db = connect()
    fq = _fts_query(query)
    if not fq:
        return []
    sql = ("select t.name, t.kind, t.package, t.summary, t.risk, length(t.usage) > 0 as has_usage, "
           "bm25(tools_fts, 10.0, 2.0, 5.0, 1.0, 0.5, 8.0) as score "
           "from tools_fts f join tools t on t.name = f.name where tools_fts match ? " +
           ("and t.kind = ? " if kind else "") + "order by score limit ?")
    try:
        rows = db.execute(sql, [fq] + ([kind] if kind else []) + [max(limit * 5, 150)]).fetchall()
    except sqlite3.OperationalError:
        return []
    # 사용법이 수집된(자주 쓰는) 도구와 바로 조회 가능한 도구를 앞으로
    rows = sorted((dict(r) for r in rows),
                  key=lambda r: r["score"] - 6 * r["has_usage"] - 3 * (r["name"] in policy.READ_RULES))
    for r in rows:
        r.pop("score")
    return rows[:limit]


def describe(name):
    db = connect()
    r = db.execute("select * from tools where name = ?", (name,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["sources"] = json.loads(d["sources"] or "[]")
    d["read_allowed"] = name in policy.READ_RULES
    return d


def stats():
    db = connect()
    r = db.execute("select value from meta where key='stats'").fetchone()
    b = db.execute("select value from meta where key='built_at'").fetchone()
    return {"built_at": b[0] if b else None, **(json.loads(r[0]) if r else {})}
