#!/bin/bash
# 初回配置（1回だけ手動。以後は自動更新）。
# ~/.local/share/dex-launcher に更新スクリプトと起動ラッパーを置き、
# 最新版を取得して desktop ファイルを配置する。
set -eu
HOME_DIR="${DEX_LAUNCHER_HOME:-$HOME/.local/share/dex-launcher}"
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$HOME_DIR/bin" "$HOME/.local/share/applications"
cp "$SRC_DIR/scripts/dex-launcher-update.sh" "$HOME_DIR/bin/dex-launcher-update"
chmod +x "$HOME_DIR/bin/dex-launcher-update"
# current 配下でモジュールが見つかるよう PYTHONPATH を通す
cat > "$HOME_DIR/bin/dex-launcher" <<EOF
#!/bin/bash
export PYTHONPATH="$HOME_DIR/current:\${PYTHONPATH:-}"
exec python3 -m dex_launcher "\$@"
EOF
chmod +x "$HOME_DIR/bin/dex-launcher"
"$HOME_DIR/bin/dex-launcher-update" --check-and-apply || [ $? -eq 10 ]
mkdir -p "$HOME/.local/share/icons"
cp "$HOME_DIR/current/dex-xreal.png" "$HOME/.local/share/icons/dex-xreal.png"
sed -e "s|@DEX_LAUNCHER_BIN@|$HOME_DIR/bin/dex-launcher|" \
    -e "s|@DEX_LAUNCHER_ICON@|$HOME/.local/share/icons/dex-xreal.png|" \
  "$HOME_DIR/current/dex-xreal.desktop" \
  > "$HOME/.local/share/applications/dex-xreal.desktop"
# 統合アプリPWAから呼ぶ受け口（dex-launcher serve）を自動起動に登録する。
# Crostini 起動時に localhost:8318 で待ち受ける。
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/dex-launcher-agent.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=dex-launcher agent
Exec=$HOME_DIR/bin/dex-launcher serve
X-GNOME-Autostart-enabled=true
DESKTOP
echo "installed: $("$HOME_DIR/bin/dex-launcher" version)"
echo "受け口は次回 Crostini 起動時から有効。今すぐ始める場合は: $HOME_DIR/bin/dex-launcher serve &"
