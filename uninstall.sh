#!/usr/bin/env bash
# Remove Nocto and hand folders back to Nautilus.
set -euo pipefail

APP_ID="io.github.nocto.Files"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
LAUNCHER="${HOME}/.local/bin/nocto"

rm -f -- "${LAUNCHER}" \
    "${DATA_HOME}/applications/${APP_ID}.desktop" \
    "${DATA_HOME}/icons/hicolor/scalable/apps/${APP_ID}.svg" \
    "${DATA_HOME}/dbus-1/services/${APP_ID}.service" \
    "${DATA_HOME}/dbus-1/services/org.freedesktop.FileManager1.service"
rm -rf -- "${DATA_HOME:?}/nocto"
# dbus-broker only rescans service files on reload.
gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
    --method org.freedesktop.DBus.ReloadConfig >/dev/null 2>&1 || true
command -v update-desktop-database >/dev/null && \
    update-desktop-database -q "${DATA_HOME}/applications" || true

if [ -f /usr/share/applications/org.gnome.Nautilus.desktop ]; then
    xdg-mime default org.gnome.Nautilus.desktop inode/directory
fi

# Drop the Noctalia template block we appended.
conf="${CONFIG_HOME}/noctalia/config.toml"
if [ -f "$conf" ] && grep -q '^\[theme\.templates\.user\.nocto\]' "$conf"; then
    python3 - "$conf" <<'EOF'
import re, sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
text = re.sub(r"\n*# Nocto file manager:[^\n]*\n\[theme\.templates\.user\.nocto\]\n(?:[^\[\n][^\n]*\n?)*",
              "\n", text)
open(path, "w", encoding="utf-8").write(text.rstrip("\n") + "\n")
EOF
fi

# Point Mod+E back at Nautilus.
if [ -d "${CONFIG_HOME}/niri" ]; then
    file="$(grep -rlF "spawn \"${LAUNCHER}\"" "${CONFIG_HOME}/niri" --include='*.kdl' 2>/dev/null | head -1 || true)"
    if [ -n "$file" ]; then
        sed -i -e "s|spawn \"${LAUNCHER}\"|spawn \"nautilus\"|" \
               -e 's|File Manager: Nocto|File Manager: Nautilus|' "$file"
    fi
fi

echo "Nocto removed. Your settings remain in ${CONFIG_HOME}/nocto (delete it if you like)."
