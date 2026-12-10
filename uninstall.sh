#!/bin/bash
# Pingbar – odinstalowanie
LABEL="com.pingbar.agent"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
for a in jira bitbucket slack calendar_ics; do
  security delete-generic-password -s pingbar -a "$a" >/dev/null 2>&1 || true
done
read -rp "Usunąć też konfigurację i historię (~/.config/pingbar)? [t/N] " a
[[ "$a" =~ ^[tTyY]$ ]] && rm -rf "$HOME/.config/pingbar"
for rc in "$HOME/.zshrc" "$HOME/.bash_profile"; do
  [[ -f "$rc" ]] && sed -i '' '/\.pingbar\/bin/d' "$rc"
done
rm -rf "$HOME/.pingbar"
echo "✓ Pingbar odinstalowany"
