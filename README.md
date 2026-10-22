# 궬 (Ghell)

CachyOS 위에 올리는 **에이전트 쉘** 첫 프로토타입. 자연어(글 또는 말)로 물으면 에이전트가 이 기기를 직접
조회해서 답하고, 기기를 바꾸는 일은 제안만 한 뒤 사용자가 승인해야 실행한다.

설계 초안: "AI 에이전트 쉘 OS 설계 초안" 문서의 0단계(기기 지도) + 1단계(읽기 전용 에이전트) + 음성 입출력.

## 빠른 시작

```sh
~/git/ghell/bin/ghell doctor          # 구성 점검
~/git/ghell/bin/ghell catalog build   # 도구 카탈로그 만들기(약 25초)
~/git/ghell/bin/ask "디스크 왜 찼어?"
~/git/ghell/bin/ask -v                # 말로 묻고(Enter로 녹음 끝) 음성으로 답 듣기
~/git/ghell/bin/ask -s "부팅 왜 느려?" # 글로 묻고 음성으로 답 듣기
~/git/ghell/bin/ghell listen          # 음성 대화 모드("그만"이라고 하면 끝)
~/git/ghell/bin/ghell log             # 오늘 실행 로그
~/git/ghell/bin/ghell gui             # 크롬OS 같은 화면(크로미움 앱 창). --kiosk 면 전체 화면
```

### 화면(GUI)

`ghell gui`는 127.0.0.1에만 열리는 작은 웹 서버를 띄우고, 크로미움 계열 브라우저(`[gui] browsers` 순서로 찾음)를
궬 전용 프로필로 `--app` 창(또는 `--kiosk` 전체 화면)으로 연다. 바탕화면, 하단 선반, 런처(Ctrl+Space), 창 네 개가 있다.

- **궬**: 글이나 말로 묻기. 도구 호출 과정이 실시간으로 보이고, 변경 제안은 카드로 떠서 실행/거절을 누른다.
  되돌리기 어려운 명령은 `yes`를 입력해야 실행 버튼이 켜진다. 관리자 암호가 필요한 명령은 화면에서는 실패하니 터미널 `ask`로.
- **시스템**: 디스크·메모리·가동 시간·실패한 서비스. 모델을 부르지 않고 조회 명령만 직접 돌린다(토큰 0).
- **실행 기록**: 오늘의 실행 로그.
- **도구**: 카탈로그 검색과 상세.
- **관리자**: 궬 자체를 고치는 창. 이 기기 사용자 계정의 로그인 암호로 잠금을 풀어야 열린다(PAM `unix_chkpwd`로 확인, 저장 안 함,
  5번 틀리면 10분 잠김, 잠금 해제는 12시간 또는 서버 재시작까지). 관리자 궬은 저장소를 읽고 `ghell_patch`로 **수정안(diff)만**
  낸다. 파일은 사람이 '적용'을 눌러야 바뀌고, 적용 즉시 파이썬·JS 문법 검사와 테스트가 돈다. 아래 버튼으로 저장(커밋+GitHub),
  되돌리기(`git stash`, 되살릴 수 있음), 궬 다시 시작(서버 코드 반영). 관리자 궬에게는 파일 쓰기나 명령 실행 도구를 주지 않는다.

탭을 닫았다 다시 열어도(컴퓨터나 서버는 그대로 둔 채) 창 배치와 대화 내용이 그대로 돌아온다 — 창 위치·크기·최소화
여부는 브라우저에 저장해 두고, 대화 내용은 실행 기록에서 같은 세션 id를 다시 불러온다 — 자정을 넘겨 날짜가 바뀌어도 새 창을 열기
전까지는 이어서 보인다(런처로 새로 질문하면 그때 새 세션이 시작된다). 좁은 화면에서는 선반이 두 줄(위: 런처+앱, 아래: 마이크·소리·모델·시계)로
자연스럽게 바뀐다. 트레이의 모델 배지는 궬이 오늘 답할 때마다 쓴 모델과 합산 비용(터미널 `ask` 포함)을 보여준다.

선반 오른쪽 마이크로 말하고, 스피커 버튼을 켜 두면 답을 소리로 읽어 준다(로컬 음성 엔진).
실행할 때마다 임의 토큰을 만들어 주소의 `#t=`로 넘기며, 모든 API는 이 토큰 헤더가 있어야 한다.
앱 메뉴에 등록하려면 `scripts/install-desktop.sh`.

### 다른 기기에서 접속(Tailscale)

서버는 늘 127.0.0.1에만 열고, 바깥은 `tailscale serve`가 tailnet 안에서만 HTTPS로 중계한다.
tailscale serve가 넣어 주는 `Tailscale-User-Login` 헤더가 설정의 `[gui] remote_logins`에 있는 계정일 때만 통과한다
(비워 두면 원격 접속 불가). HTTPS라 폰 브라우저에서도 마이크가 된다. 원격 접속은 실행 기록에 `via=remote:계정`으로 남는다.

```sh
# 1) ~/.config/ghell/config.toml
#    [gui]
#    remote_logins = ["내-tailscale-계정@example.com"]
# 2) 서버 상시 실행(사용자 서비스)
cp scripts/ghell-gui.service ~/.config/systemd/user/ && systemctl --user enable --now ghell-gui
# 3) tailnet에 HTTPS로 열기(operator가 아니면 sudo 필요)
sudo tailscale serve --bg --https=443 http://127.0.0.1:8765
# 되돌리기: sudo tailscale serve --https=443 off ; systemctl --user disable --now ghell-gui
```

`bin/`을 PATH에 넣거나 `ln -s ~/git/ghell/bin/ask ~/.local/bin/ask` 하면 `ask "질문"` 한 줄로 부를 수 있다.
본체는 외부 파이썬 패키지를 쓰지 않는다(표준 라이브러리 + 기기에 이미 있는 pw-record, mpv, ffmpeg). 로컬 음성 엔진만 전용 venv에 따로 설치한다.

## 구조

| 층 | 파일 | 하는 일 |
|---|---|---|
| 5. 인터페이스 | `ghell/cli.py`, `ghell/voice.py` | `ask`, 음성 녹음→인식→답→합성→재생, 승인 화면 |
| 4. 에이전트 코어 | `ghell/brain.py` | 두뇌 교체 지점. 지금은 `claude` CLI(클라우드)를 내장 도구 없이 agent-sh 도구만 쥐여서 실행 |
| 3. 도구 카탈로그 | `ghell/catalog.py` | pacman, whatis/man, systemd, rea(문서 없는 바이너리 정적 분석)로 SQLite+FTS5 카탈로그 생성 |
| 2. 정책 | `ghell/policy.py` | 조회 허용 목록, 쓰기 옵션 차단, 개인 파일 경로 차단, 변경 위험도 분류 |
| 1. 실행·로그 | `ghell/sysexec.py`, `ghell/logbook.py` | 셸 없이 argv/파이프 실행, 모든 호출을 JSONL로 기록 |

`ghell/mcp_server.py`가 agent-sh MCP 서버(stdio)다. 도구는 넷이다.

- `catalog_search`, `catalog_describe`: 이 기기에서 쓸 수 있는 프로그램·서비스 찾기
- `sys_read`: 조회 명령 즉시 실행(파이프는 단계별 argv 배열로)
- `sys_propose`: 변경 명령을 제안으로만 기록. `ask`가 대화 끝에 하나씩 승인을 묻고, 승인한 것만 실행한다.
  삭제처럼 되돌리기 어려운 명령은 `yes`를 직접 입력해야 한다.

다른 MCP 클라이언트에서도 쓸 수 있다: `python3 -m ghell.mcp_server` (작업 폴더를 저장소 루트로, 또는 `PYTHONPATH` 지정).

## 실행 로그

`~/.local/share/ghell/logs/YYYY-MM-DD.jsonl`, 한 줄에 한 건. 필드: `ts`, `session`, `actor`(user/agent/ghell),
`action`(ask, sys_read, sys_propose, approve, reject, execute, answer…), `why`(에이전트가 적은 이유), `args`, `status`,
`exit_code`, `ms`, `output_head`(출력 앞부분, 설정으로 끌 수 있음).

## 설정과 배포

저장소에는 기기 경로나 개인정보가 없다. 전부 `~/.config/ghell/config.toml`(또는 `$GHELL_CONFIG`)에서 덮어쓴다.
`config.example.toml`에 모든 키와 기본값이 있다.

- `[user]` 이름(비워두면 프롬프트에 안 넣음), 언어
- `[paths]` 데이터 폴더, rea 경로, 카탈로그가 참고할 셸 기록 파일(`[]`이면 읽지 않음. 명령 이름만 집계하고 인자는 저장 안 함)
- `[brain]` 두뇌 공급자/명령/모델
- `[policy]` 읽지 않을 경로·파일명 패턴, 시간 제한, 로그에 남길 출력 길이
- `[voice]` 인식·합성 공급자, 녹음/재생 명령

### 음성 공급자

- `local`(기본): 이 기기에서 오픈소스 모델로 처리. 인터넷과 API 키가 필요 없다.
  [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 위에서 인식은 Zipformer 한국어(int8),
  합성은 Supertonic 3(int8, 화자 10명 `local_tts_speaker`)을 쓴다. 4코어 CPU에서 합성 약 0.5배속, 인식 1초 미만.
  `scripts/install-voice.sh`가 사용자 폴더에 venv와 모델(약 210MB)을 받는다(sudo·시스템 패키지 불필요).
- `google-free`: 키 없이 쓰는 구글 웹 음성 엔드포인트. 개인 시험용으로는 바로 되지만 공식 API가 아니어서
  언제든 막힐 수 있고, 다른 사람에게 배포할 때 쓰면 안 된다.
- `openai`: OpenAI 호환 API(`openai_base_url`, 키는 `OPENAI_API_KEY` 등 환경변수). 배포용으로 권장.
- `none`: 끔.

## 테스트

```sh
python3 -m unittest discover tests   # 정책(허용/차단) 회귀 테스트
ghell voice-test                     # 마이크 없이 합성→인식 왕복 확인
```

## 아직 없는 것(다음 단계)

- 변경 전 btrfs/snapper 스냅샷과 한 번에 되돌리기(설계 2단계)
- 침묵 감지 녹음, 호출어("궬아"), 데스크톱 알림
- 로컬 모델 두뇌
- 기본 쉘 교체(설계 3단계)
