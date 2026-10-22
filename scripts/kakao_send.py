#!/usr/bin/env python3
"""카카오톡(wine)으로 '나와의 채팅'에 메시지를 보낸다. xdotool로 창을 조작한다.

사용:  python3 scripts/kakao_send.py "보낼 메시지"
       python3 scripts/kakao_send.py --dry-run "메시지"   # 창만 찾고 입력은 안 함

궬은 이 스크립트를 sys_read가 아니라 sys_propose로 제안한다(= 사용자 승인 후에만 실행).
전제: wine으로 카카오톡이 설치·로그인돼 있고 X11/XWayland 창으로 떠 있어야 한다.
주의: 아직 실제 화면에서 시험하지 않았다. 창 제목, 대기 시간, 단축키는 환경변수로 조정한다.
  KAKAO_WIN_NAME   창 제목 정규식(기본 '카카오톡|KakaoTalk')
  KAKAO_SELF_CHAT  '나와의 채팅'으로 쓸 대화방 이름(기본 내 프로필 이름을 직접 지정 권장)
  KAKAO_DELAY      단계 사이 대기 초(기본 0.8)
"""

import os
import shutil
import subprocess
import sys
import time

WIN = os.environ.get("KAKAO_WIN_NAME", "카카오톡|KakaoTalk")
CHAT = os.environ.get("KAKAO_SELF_CHAT", "")
DELAY = float(os.environ.get("KAKAO_DELAY", "0.8"))


def x(*args, check=True):
    r = subprocess.run(["xdotool", *args], capture_output=True, text=True, timeout=20)
    if check and r.returncode != 0:
        raise SystemExit(f"xdotool {' '.join(args[:2])} 실패: {r.stderr.strip()}")
    return r.stdout.strip()


def paste(text, win):
    """입력기(IME)를 거치지 않고 클립보드에 넣어 Ctrl+V로 붙여넣는다(한글 깨짐 회피)."""
    if not shutil.which("xclip"):
        raise SystemExit("xclip 이 없습니다(pacman -S xclip)")
    subprocess.run(["xclip", "-selection", "clipboard"], input=text.encode("utf-8"),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    time.sleep(0.3)
    x("key", "--clearmodifiers", "ctrl+v")


def main(argv):
    dry = "--dry-run" in argv
    words = [a for a in argv if a != "--dry-run"]
    msg = " ".join(words).strip()
    if not msg and not dry:
        raise SystemExit("보낼 메시지가 필요합니다")
    if not shutil.which("xdotool"):
        raise SystemExit("xdotool 이 없습니다(pacman -S xdotool)")
    if not CHAT:
        raise SystemExit("KAKAO_SELF_CHAT 환경변수에 '나와의 채팅' 대화방 이름을 지정하세요")
    ids = x("search", "--onlyvisible", "--name", WIN, check=False).split()
    if not ids:
        raise SystemExit("카카오톡 창을 찾지 못했습니다. wine 으로 카카오톡을 먼저 실행하세요")
    win = ids[-1]
    print(f"창 {win} 찾음", flush=True)
    if dry:
        return
    x("windowactivate", "--sync", win)
    time.sleep(DELAY)
    x("key", "--window", win, "ctrl+f")          # 친구/채팅 검색
    time.sleep(DELAY)
    paste(CHAT, win)
    time.sleep(DELAY * 2)
    x("key", "Return")                            # 첫 결과로 대화방 열기
    time.sleep(DELAY * 2)
    paste(msg, win)
    time.sleep(DELAY)
    x("key", "Return")                            # 전송
    print("전송 키 입력 완료(실제 도착은 카카오톡 창에서 확인)", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
