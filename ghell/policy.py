"""정책 층: 명령을 '조회(read)'와 '변경(change)'으로 가르고, 조회만 자동 실행한다.

원칙
- 셸을 거치지 않는다. 명령은 argv 배열로만 받고, 파이프는 단계별 argv 목록으로 받는다.
- 허용 목록(allowlist) 방식이다. 목록에 없는 프로그램은 전부 '변경'으로 본다.
- 각 프로그램마다 쓰기 동작이 되는 하위명령/옵션을 막는다(예: find -delete, journalctl --vacuum).
- 개인 파일(키, 토큰, 브라우저 프로필 등)은 경로가 인자에 보이면 거부한다.
"""

import fnmatch
import os
import re
from pathlib import Path

from . import config


class Denied(Exception):
    pass


def _any(args):
    return None


def _forbid_opts(*bad):
    def check(args):
        for a in args:
            for b in bad:
                if a == b or (b.endswith("=") and a.startswith(b)) or (
                        b.startswith("--") and a.startswith(b + "=")):
                    return f"옵션 {a} 은(는) 변경 동작이라 조회로 실행할 수 없습니다"
        return None
    return check


def _subcommands(allowed, opts_ok=True):
    """첫 번째 비옵션 인자가 allowed 안에 있어야 한다(없으면 기본 동작 허용 여부는 None 키)."""
    def check(args):
        pos = [a for a in args if not a.startswith("-")]
        if not pos:
            return None if None in allowed else "하위 명령이 필요합니다"
        if pos[0] not in allowed:
            return f"하위 명령 '{pos[0]}' 은(는) 조회 허용 목록에 없습니다 (허용: {', '.join(sorted(x for x in allowed if x))})"
        return None
    return check


def _systemctl(args):
    ok = {None, "status", "list-units", "list-unit-files", "list-timers", "list-sockets",
          "list-dependencies", "list-jobs", "list-machines", "show", "cat", "is-active",
          "is-enabled", "is-failed", "is-system-running", "get-default", "show-environment"}
    r = _subcommands(ok)(args)
    if r:
        return r
    if "show-environment" in args:
        return "show-environment는 비밀값이 섞일 수 있어 막아 두었습니다"
    return None


def _journalctl(args):
    return _forbid_opts("--vacuum-size", "--vacuum-time", "--vacuum-files", "--rotate",
                        "--flush", "--sync", "--relinquish-var", "--smart-relinquish-var",
                        "--setup-keys", "--update-catalog", "-f", "--follow")(args)


def _find(args):
    return _forbid_opts("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint",
                        "-fprint0", "-fprintf", "-fls")(args)


def _ip(args):
    write = {"add", "del", "delete", "set", "flush", "change", "replace", "append",
             "save", "restore", "exec", "attach", "detach", "prepend"}
    for a in args:
        if a in write:
            return f"ip {a} 은(는) 네트워크 설정 변경입니다"
    return None


def _pacman(args):
    if not args:
        return "pacman은 조회 옵션(-Q, -Ss, -Si)과 함께만 실행합니다"
    op = args[0]
    if op.startswith("-Q") or op in ("--query",):
        return _forbid_opts("--dbpath")(args)
    if re.fullmatch(r"-S[sil]+", op) and not re.search(r"[yu]", op[2:]):
        return None
    if op in ("-F", "-Fl", "-Fs", "-Fx", "-Fo") or (op.startswith("-F") and "y" not in op):
        return None
    return f"pacman {op} 은(는) 설치/삭제/동기화라 승인이 필요합니다"


def _docker(args):
    pos = [a for a in args if not a.startswith("-")]
    if not pos:
        return "하위 명령이 필요합니다"
    s = pos[0]
    if s in ("ps", "images", "info", "version", "inspect", "top", "port", "history"):
        return None
    if s == "logs":
        return _forbid_opts("-f", "--follow")(args)
    if s == "stats":
        return None if "--no-stream" in args else "docker stats 는 --no-stream 과 함께만 실행합니다"
    if s == "system" and len(pos) > 1 and pos[1] in ("df", "info"):
        return None
    if s in ("container", "image", "volume", "network") and len(pos) > 1 and pos[1] in ("ls", "list", "inspect"):
        return None
    if s == "compose" and len(pos) > 1 and pos[1] in ("ps", "ls", "config", "images", "top"):
        return None
    return f"docker {s} 은(는) 조회 허용 목록에 없습니다"


def _nvidia_smi(args):
    return _forbid_opts("-pm", "--persistence-mode", "-pl", "--power-limit", "-r",
                        "--gpu-reset", "-ac", "--applications-clocks", "-rac", "-c",
                        "--compute-mode", "-e", "--ecc-config", "-lgc", "-rgc", "-lmc", "-rmc")(args)


def _top(args):
    return None if "-b" in args or any(a.startswith("-b") for a in args) else "top 은 -b -n1 처럼 배치 모드로만 실행합니다"


def _dmesg(args):
    return _forbid_opts("-C", "--clear", "-c", "--read-clear", "-D", "--console-off",
                        "-E", "--console-on", "-n", "--console-level", "-w", "--follow")(args)


def _sort(args):
    return _forbid_opts("-o", "--output")(args)


def _nmcli(args):
    bad = {"up", "down", "modify", "add", "delete", "connect", "disconnect", "reload",
           "load", "import", "export", "on", "off", "edit", "clone", "rescan", "set"}
    for a in args:
        if a in bad:
            return f"nmcli {a} 은(는) 네트워크 설정 변경입니다"
    return None


def _btrfs(args):
    pos = [a for a in args if not a.startswith("-")]
    pairs = {("filesystem", "df"), ("filesystem", "show"), ("filesystem", "usage"),
             ("subvolume", "list"), ("subvolume", "show"), ("device", "stats"),
             ("device", "usage"), ("qgroup", "show"), ("scrub", "status"), ("balance", "status")}
    if len(pos) >= 2 and (pos[0], pos[1]) in pairs:
        return None
    return "btrfs 는 조회 하위 명령(filesystem df/usage, subvolume list 등)만 허용됩니다"


def _rea(args):
    """rea는 리버스 엔지니어링 도구라 런타임 관측(frida)·갱신(update)·MCP 같은 위험한 하위명령이 많다.
    그래서 파일을 실행하지 않고 문자열만 찾는 `rea search <로컬 경로>` 하나만, 알려진 옵션만 허용한다."""
    if not args or args[0] != "search":
        return "rea 는 'rea search <경로> ...'(정적 읽기)만 조회로 실행합니다"
    takes_value = {"--pattern", "--mode", "--provider", "--format", "--token-limit", "--token-offset"}
    prov = config.load()["catalog"]["rea_provider"]
    pos, seen_provider, i = [], False, 1
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            name, eq, val = a.partition("=")
            if name not in takes_value:
                return f"rea 옵션 {name} 은(는) 조회 허용 목록에 없습니다 (허용: {', '.join(sorted(takes_value))})"
            if not eq:
                i += 1
                if i >= len(args):
                    return f"rea 옵션 {name} 에 값이 필요합니다"
                val = args[i]
            if name == "--provider":
                seen_provider = True
                if val != prov:
                    return f"rea 공급자는 설정값({prov})만 쓸 수 있습니다"
        elif a.startswith("-"):
            return f"rea 옵션 {a} 은(는) 허용되지 않습니다"
        else:
            pos.append(a)
        i += 1
    if len(pos) != 1:
        return "rea search 는 읽을 경로 하나가 필요합니다"
    if "://" in pos[0] or not os.path.exists(pos[0]):
        return "rea search 는 이 기기에 있는 파일·폴더만 읽습니다(URL 불가)"
    if not seen_provider:
        return f"rea search 는 --provider {prov} 와 함께만 실행합니다"
    return None


# 프로그램 → 검사 함수. 여기 없는 프로그램은 전부 '변경'으로 분류된다.
READ_RULES = {
    # 시스템 상태
    "df": _any, "du": _any, "free": _any, "uptime": _any, "uname": _any, "lscpu": _any,
    "lsblk": _any, "findmnt": _any, "lsusb": _any, "lspci": _any, "sensors": _any,
    "nproc": _any, "whoami": _any, "id": _any, "date": _any, "hostname": _any,
    "who": _any, "w": _any, "last": _any, "vmstat": _any, "iostat": _any, "lsmem": _any,
    "ps": _any, "pgrep": _any, "pstree": _any, "lsof": _any, "ss": _any, "top": _top,
    "dmesg": _dmesg, "nvidia-smi": _nvidia_smi, "inxi": _any, "fastfetch": _any,
    "lsmod": _any, "swapon": _forbid_opts("-a", "--all", "-d", "--discard", "-p", "--priority", "-f", "--fixpgsz"),
    # systemd
    "systemctl": _systemctl, "journalctl": _journalctl,
    "systemd-analyze": _subcommands({None, "time", "blame", "critical-chain", "security",
                                     "plot", "dot", "verify", "calendar", "timespan",
                                     "timestamp", "unit-paths", "cat-config"}),
    "loginctl": _subcommands({None, "list-sessions", "session-status", "show-session",
                              "list-users", "user-status", "show-user", "list-seats", "seat-status"}),
    "hostnamectl": _subcommands({None, "status"}),
    "timedatectl": _subcommands({None, "status", "show", "list-timezones", "timesync-status"}),
    "localectl": _subcommands({None, "status", "list-locales", "list-keymaps"}),
    "coredumpctl": _subcommands({None, "list", "info"}),
    "resolvectl": _subcommands({None, "status", "query", "statistics", "dns", "domain"}),
    "busctl": _subcommands({"list", "status", "tree", "introspect"}),
    # 네트워크
    "ip": _ip, "nmcli": _nmcli, "ping": _forbid_opts("-f"), "dig": _any, "host": _any,
    # 패키지
    "pacman": _pacman, "expac": _any, "pactree": _any, "checkupdates": _any,
    # 파일 읽기
    "ls": _any, "stat": _any, "file": _any, "wc": _any, "head": _any, "tail": _forbid_opts("-f", "-F", "--follow"),
    "cat": _any, "realpath": _any, "readlink": _any, "tree": _forbid_opts("-o"), "find": _find,
    "grep": _any, "rg": _forbid_opts("--pre"), "which": _any, "whatis": _any, "apropos": _any,
    "man": _forbid_opts("-H", "--html", "-X", "-Z"), "md5sum": _any, "sha256sum": _any,
    "getent": _any, "groups": _any, "lsattr": _any, "ncdu": _forbid_opts("-e", "--enable-delete"),
    # 파이프용 필터
    "sort": _sort, "uniq": _forbid_opts(), "cut": _any, "tr": _any, "column": _any, "nl": _any,
    # 컨테이너·파일시스템
    "docker": _docker, "snapper": _subcommands({"list", "list-configs", "status", "diff"}),
    "btrfs": _btrfs,
    # 바이너리 정적 분석(문서 없는 프로그램의 옵션·문자열 찾기)
    "rea": _rea,
}

# uniq는 두 번째 위치 인자가 출력 파일이라 따로 막는다.
def _uniq(args):
    pos = [a for a in args if not a.startswith("-")]
    return "uniq 출력 파일 인자는 허용되지 않습니다" if len(pos) > 1 else None


READ_RULES["uniq"] = _uniq

# 변경 명령의 위험도(승인 화면에 표시). 목록에 없으면 'change'.
DESTRUCTIVE = {"rm", "rmdir", "dd", "mkfs", "shred", "wipefs", "fdisk", "parted", "sgdisk",
               "truncate", "mkswap", "cryptsetup", "lvremove", "vgremove", "pvremove"}
PRIVILEGED = {"sudo", "doas", "pkexec", "su", "run0"}


def _path_of(arg):
    """인자가 경로처럼 보이면 실제 경로, 아니면 None."""
    if not arg:
        return None
    val = arg.split("=", 1)[1] if arg.startswith("-") and "=" in arg else arg
    if val.startswith("-"):
        return None
    if "/" in val or val.startswith("~") or val.startswith(".") or os.path.exists(val):
        try:
            return os.path.realpath(os.path.expanduser(val))
        except (ValueError, OSError):
            return None
    return None


def _deny_dirs():
    return [os.path.realpath(os.path.expanduser(d)) for d in config.load()["policy"]["deny_paths"]]


def _deny_hit(arg, recursive=False):
    p = _path_of(arg)
    if p is None:
        return None
    for dp in _deny_dirs():
        if p == dp or p.startswith(dp.rstrip("/") + "/"):
            return dp
        # 재귀로 내용을 읽는 명령이 금지 경로의 상위 폴더를 훑으면 거부
        if recursive and (p == "/" or dp.startswith(p.rstrip("/") + "/")):
            return dp
    for pat in config.load()["policy"]["deny_names"]:
        if fnmatch.fnmatch(os.path.basename(p), pat):
            return pat
    return None


def _reads_recursively(prog, args):
    if prog in ("rg", "rea"):  # rea search 는 폴더를 주면 안쪽을 훑는다
        return True
    if prog == "grep":
        return any(a in ("-r", "-R", "--recursive", "--dereference-recursive")
                   or re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*", a) for a in args)
    return False


def check_read(argv):
    """조회로 실행해도 되면 None, 아니면 이유 문자열."""
    if not argv or not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        return "명령은 문자열 배열(argv)이어야 합니다"
    prog = os.path.basename(argv[0])
    if prog != argv[0]:
        return "프로그램은 경로 없이 이름만 씁니다(PATH에서 찾음)"
    rule = READ_RULES.get(prog)
    if rule is None:
        return f"'{prog}' 은(는) 조회 허용 목록에 없습니다. 변경이 필요하면 sys_propose로 제안하세요"
    r = rule(argv[1:])
    if r:
        return r
    rec = _reads_recursively(prog, argv[1:])
    for a in argv[1:]:
        hit = _deny_hit(a, rec)
        if hit:
            return f"'{a}' 은(는) 개인 정보 보호 경로/파일({hit})이라 읽지 않습니다"
    return None


def classify_change(argv):
    if not argv:
        return "change"
    prog = os.path.basename(argv[0])
    rest = argv[1:]
    if prog in PRIVILEGED:
        inner = classify_change(rest[0:] if rest and not rest[0].startswith("-") else rest[1:])
        return "destructive" if inner == "destructive" else "privileged"
    if prog in DESTRUCTIVE or prog.startswith("mkfs"):
        return "destructive"
    if prog == "pacman" and rest and re.match(r"-R", rest[0]):
        return "destructive"
    return "change"


def safe_env():
    keep = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update({"TERM": "dumb", "PAGER": "cat", "SYSTEMD_PAGER": "cat", "MANPAGER": "cat",
                "SYSTEMD_COLORS": "0", "NO_COLOR": "1", "MANWIDTH": "100"})
    return env
