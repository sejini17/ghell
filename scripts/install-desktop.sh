#!/bin/sh
# 앱 메뉴(KDE/GNOME)에 "궬" 항목을 추가한다. 사용자 폴더(~/.local/share/applications)에만 쓴다.
# 지우려면: rm ~/.local/share/applications/ghell.desktop
set -eu
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/ghell.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=궬
Comment=이 기기에 묻고 시키는 에이전트 쉘
Exec=$ROOT/bin/ghell gui
Icon=$ROOT/ghell/web/shell.svg
Terminal=false
Categories=System;Utility;
DESK
echo "추가함: ~/.local/share/applications/ghell.desktop"
