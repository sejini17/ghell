"""설정 로딩.

저장소에는 기기·개인 정보가 하나도 들어가지 않는다. 경로, 개인정보, 모델/음성 공급자는
전부 사용자 설정 파일(기본 ~/.config/ghell/config.toml, $GHELL_CONFIG로 변경)에서 읽고,
없으면 아래 DEFAULTS를 쓴다. 다른 사람에게 배포할 때는 config.example.toml만 복사하면 된다.
"""

import copy
import os
import tomllib
from pathlib import Path

DEFAULTS = {
    "user": {
        # 사람 이름 같은 개인정보는 기본값이 없다. 비워두면 프롬프트에 넣지 않는다.
        "name": "",
        "language": "ko",
    },
    "paths": {
        "data_dir": "~/.local/share/ghell",
        # rea 실행 파일. PATH에 있으면 이름만, 아니면 절대경로.
        "rea_bin": "rea",
        # 카탈로그의 "자주 쓰는 프로그램"을 고를 때 참고할 셸 기록. []이면 읽지 않는다.
        "history_files": ["~/.zsh_history", "~/.bash_history"],
    },
    "catalog": {
        "history_top": 60,       # 셸 기록에서 뽑을 상위 명령 수
        "rea_provider": "kuna",  # rea 정적 분석 공급자
        "rea_timeout": 60,
        "workers": 4,
    },
    "brain": {
        # 두뇌 교체 지점. 지금은 claude-code(클라우드)만 구현.
        "provider": "claude-code",
        "command": "claude",
        "model": "",             # 비우면 CLI 기본 모델
        "max_turns": 12,
    },
    "policy": {
        # sys_read가 절대 읽지 않는 경로(접두어)와 파일명 패턴.
        "deny_paths": [
            "~/.ssh", "~/.gnupg", "~/.claude", "~/.config/ghell",
            "~/.local/share/keyrings", "~/.mozilla", "~/.config/google-chrome",
            "~/.config/chromium", "/etc/shadow", "/etc/gshadow", "/etc/sudoers",
        ],
        "deny_names": [
            ".env", ".env.*", "*.pem", "*.key", "id_rsa*", "id_ed25519*",
            "*credentials*", "*secret*", "*token*", "*.kdbx", "*sessions.json",
        ],
        # true면 sys_propose 제안을 승인 없이 바로 실행한다(모든 변경 명령, rm 등 포함). 기본은 꺼짐.
        # 실행 결과는 에이전트에게 돌아가고 실행 로그에 via=auto 로 남는다. sudo 암호는 받을 수 없어 sudo 명령은 실패한다.
        "auto_approve": False,
        "timeout": 20,
        "max_output": 20000,
        # 실행 로그에 출력 앞부분을 몇 글자 남길지(0이면 안 남김).
        "log_output_chars": 400,
    },
    "gui": {
        "port": 8765,
        # 앞에서부터 찾은 첫 크로미움 계열 브라우저로 앱 창을 연다.
        "browsers": ["chromium", "google-chrome-stable", "google-chrome", "brave"],
        # 다른 기기에서 접속 허용: tailscale serve가 붙여 주는 Tailscale-User-Login 헤더가
        # 이 목록에 있는 계정이면 통과. 비워 두면 외부 접속 불가(이 기기 토큰만). 서버는 항상 127.0.0.1에만 열린다.
        "remote_logins": [],
    },
    "voice": {
        # 음성 인식(stt)·합성(tts) 공급자: local | google-free | openai | none
        # local = 이 기기에서 오픈소스 모델로 처리(sherpa-onnx, scripts/install-voice.sh로 설치)
        "stt": "local",
        "tts": "local",
        "local_venv": "~/.local/share/ghell/venv",
        "local_models_dir": "~/.local/share/ghell/models",
        "local_tts_speaker": 0,     # Supertonic 화자 번호 0~9
        "local_tts_speed": 1.0,
        "local_threads": 4,
        "language": "ko-KR",
        "openai_base_url": "https://api.openai.com/v1",
        "openai_api_key_env": "OPENAI_API_KEY",
        "openai_stt_model": "gpt-4o-mini-transcribe",
        "openai_tts_model": "gpt-4o-mini-tts",
        "openai_tts_voice": "alloy",
        "record_command": ["pw-record", "--rate", "16000", "--channels", "1",
                           "--format", "s16"],
        "player_command": ["mpv", "--no-video", "--really-quiet"],
        "max_record_seconds": 30,
    },
}


def _merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def config_path():
    return Path(os.environ.get("GHELL_CONFIG", "~/.config/ghell/config.toml")).expanduser()


_cache = None


def load():
    global _cache
    if _cache is not None:
        return _cache
    cfg = copy.deepcopy(DEFAULTS)
    p = config_path()
    if p.exists():
        with open(p, "rb") as f:
            _merge(cfg, tomllib.load(f))
    _cache = cfg
    return cfg


def expand(p):
    return Path(os.path.expandvars(str(p))).expanduser()


def data_dir():
    d = expand(load()["paths"]["data_dir"])
    d.mkdir(parents=True, exist_ok=True)
    return d
