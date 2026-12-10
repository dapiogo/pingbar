#!/bin/bash
# Pingbar – instalator / aktualizator.  Użycie:  bash install.sh
# Można go uruchamiać wielokrotnie: pyta tylko o to, czego jeszcze brakuje.
set -euo pipefail

APP_DIR="$HOME/.pingbar"
CFG_DIR="$HOME/.config/pingbar"
LABEL="com.pingbar.agent"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
SERVICE="pingbar"
SRC="$(cd "$(dirname "$0")" && pwd)"

bold() { printf "\033[1m%s\033[0m\n" "$*"; }
ok()   { printf "  \033[32m✓\033[0m %s\n" "$*"; }
warn() { printf "  \033[33m!\033[0m %s\n" "$*"; }
ask_yes() { local a; read -rp "$1 [t/N] " a; [[ "$a" =~ ^[tTyY]$ ]]; }
has_secret() { security find-generic-password -s "$SERVICE" -a "$1" -w >/dev/null 2>&1; }

[[ "$(uname)" == "Darwin" ]] || { echo "Pingbar działa tylko na macOS."; exit 1; }
if ! command -v python3 >/dev/null || ! python3 -c "import sys; sys.exit(sys.version_info < (3, 9))" 2>/dev/null; then
  echo "Potrzebny jest Python 3.9+. Zainstaluj narzędzia Apple:  xcode-select --install"
  echo "i uruchom instalator ponownie."
  exit 1
fi

bold "🔔 Pingbar – instalacja"

# ---------------------------------------------------------------- migracja
OLD_LABEL="com.singu.notifier"
if [[ -f "$HOME/Library/LaunchAgents/$OLD_LABEL.plist" ]]; then
  launchctl bootout "gui/$(id -u)/$OLD_LABEL" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/$OLD_LABEL.plist"
  rm -rf "$HOME/.singu-notifier"
  ok "Wyłączono starą wersję (singu-notifier)"
fi
for a in jira bitbucket slack calendar_ics; do
  if ! has_secret "$a"; then
    v=$(security find-generic-password -s singu-notifier -a "$a" -w 2>/dev/null || true)
    if [[ -n "$v" ]]; then
      security add-generic-password -U -s "$SERVICE" -a "$a" -w "$v"
      ok "Przeniesiono zapisany sekret: $a"
    fi
  fi
done
if [[ -d "$HOME/.config/singu-notifier" && ! -f "$CFG_DIR/config.json" ]]; then
  mkdir -p "$CFG_DIR"
  cp "$HOME/.config/singu-notifier/config.json" "$CFG_DIR/" 2>/dev/null || true
  cp "$HOME/.config/singu-notifier/state.json" "$CFG_DIR/" 2>/dev/null || true
  ok "Przeniesiono konfigurację ze starej wersji"
fi

# ---------------------------------------------------------------- 1. pliki + Python
bold "1/5  Instaluję aplikację"
mkdir -p "$APP_DIR/bin" "$CFG_DIR"
cp "$SRC/pingbar.py" "$SRC/uninstall.sh" "$APP_DIR/"
cp "$SRC/bin/pingbar" "$APP_DIR/bin/pingbar"
chmod +x "$APP_DIR/bin/pingbar" "$APP_DIR/uninstall.sh"
echo "$SRC" > "$APP_DIR/source_dir"
[[ -x "$APP_DIR/venv/bin/python" ]] || python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$SRC/requirements.txt"
PY="$APP_DIR/venv/bin/python"
ok "Aplikacja i biblioteki zainstalowane"

# komenda `pingbar` w terminalu
LINE='export PATH="$HOME/.pingbar/bin:$PATH"'
for rc in "$HOME/.zshrc" "$HOME/.bash_profile"; do
  [[ -f "$rc" || "$rc" == "$HOME/.zshrc" ]] || continue
  grep -qF "$LINE" "$rc" 2>/dev/null || { echo "$LINE" >> "$rc"; }
done
ok "Komenda 'pingbar' dostępna (w nowym oknie Terminala)"

# ---------------------------------------------------------------- 2. konfiguracja
bold "2/5  Konfiguracja"
if [[ ! -f "$CFG_DIR/config.json" ]]; then
  DEF_SITE=$("$PY" -c "import json;print(json.load(open('$SRC/config.example.json')).get('jira_site',''))")
  DEF_WS=$("$PY" -c "import json;print(json.load(open('$SRC/config.example.json')).get('bitbucket_workspace',''))")
  DEF_REPOS=$("$PY" -c "import json;print(','.join(json.load(open('$SRC/config.example.json')).get('bitbucket_repos',[])))")
  read -rp "  Twój mail w Atlassian (ten do logowania do Jiry): " EMAIL
  read -rp "  Adres Jiry [${DEF_SITE:-https://firma.atlassian.net}]: " SITE;  SITE=${SITE:-$DEF_SITE}
  read -rp "  Workspace Bitbucket [${DEF_WS}]: " WS;                        WS=${WS:-$DEF_WS}
  read -rp "  Repozytoria Bitbucket, po przecinku [${DEF_REPOS}]: " REPOS;  REPOS=${REPOS:-$DEF_REPOS}
  "$PY" - "$SRC/config.example.json" "$CFG_DIR/config.json" "$EMAIL" "$SITE" "$WS" "$REPOS" <<'PY'
import json, sys
src, dst, email, site, ws, repos = sys.argv[1:]
cfg = json.load(open(src))
cfg.update(email=email.strip(), jira_site=site.strip().rstrip("/"),
           bitbucket_workspace=ws.strip(),
           bitbucket_repos=[r.strip() for r in repos.split(",") if r.strip()])
json.dump(cfg, open(dst, "w"), indent=2, ensure_ascii=False)
PY
  chmod 600 "$CFG_DIR/config.json"
  ok "Zapisano $CFG_DIR/config.json"
else
  ok "Konfiguracja już istnieje – zostawiam (zmiana: pingbar config)"
fi

# ---------------------------------------------------------------- 3. tokeny
bold "3/5  Tokeny Atlassian"
echo "  Tokeny tworzysz na: https://id.atlassian.com/manage-profile/security/api-tokens"
echo "  Instrukcja krok po kroku: README.md → „Tokeny”"
for t in jira bitbucket; do
  if has_secret "$t"; then
    ok "Token $t już zapisany (zmiana: pingbar set $t)"
  else
    "$PY" "$APP_DIR/pingbar.py" set "$t" || warn "Pominięto – dodasz później: pingbar set $t"
  fi
done

# ---------------------------------------------------------------- 4. kalendarz + slack
bold "4/5  Kalendarz i Slack (opcjonalnie)"
if has_secret calendar_ics; then
  ok "Link ICS kalendarza już zapisany (zmiana: pingbar set ics)"
elif ask_yes "  Dodać teraz link ICS kalendarza Outlook? (instrukcja w README)"; then
  "$PY" "$APP_DIR/pingbar.py" set ics || warn "Dodasz później: pingbar set ics"
else
  warn "Bez linku ICS aplikacja spróbuje użyć Kalendarza macOS. Dodasz później: pingbar set ics"
fi
if has_secret slack; then
  ok "Token Slack już zapisany"
elif ask_yes "  Włączyć powiadomienia ze Slacka? (wymaga utworzenia aplikacji Slack – README)"; then
  "$PY" "$APP_DIR/pingbar.py" set slack && "$PY" - "$CFG_DIR/config.json" <<'PY'
import json, sys
p = sys.argv[1]; cfg = json.load(open(p)); cfg["slack_enabled"] = True
json.dump(cfg, open(p, "w"), indent=2, ensure_ascii=False)
PY
fi

# terminal-notifier = klikalne powiadomienia
if ! command -v terminal-notifier >/dev/null && [[ ! -x /opt/homebrew/bin/terminal-notifier && ! -x /usr/local/bin/terminal-notifier ]]; then
  if command -v brew >/dev/null; then
    brew install terminal-notifier >/dev/null 2>&1 && ok "Zainstalowano terminal-notifier" \
      || warn "Nie udało się zainstalować terminal-notifier – kliknięcie w powiadomienie nie otworzy linku"
  else
    warn "Brak Homebrew – powiadomienia działają, ale kliknięcie w nie nie otworzy linku (README)"
  fi
fi

# ---------------------------------------------------------------- 5. autostart
bold "5/5  Uruchamiam"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>$APP_DIR/pingbar.py</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$CFG_DIR/stdout.log</string>
  <key>StandardErrorPath</key><string>$CFG_DIR/stderr.log</string>
</dict>
</plist>
EOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
sleep 2
echo
"$PY" "$APP_DIR/pingbar.py" doctor || true
echo
bold "✅ Gotowe! Ikonka 🔔 jest w pasku menu (u góry ekranu)."
echo "   • Pierwsze sprawdzenie tylko zapamiętuje stan – powiadomienia przychodzą przy kolejnych zmianach."
echo "   • Coś nie działa? Otwórz nowe okno Terminala i wpisz:  pingbar doctor"
