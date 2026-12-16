#!/bin/sh
# Installs Framewright for you alone, without administrator rights. Remove it with:  ./install.sh --remove
set -e
here="$(cd "$(dirname "$0")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
to="$HOME/.local/opt/framewright"   # not where projects and settings are, so removing the app keeps those
rm -rf "$to"
rm -f "$data/applications/framewright.desktop" "$data/mime/packages/framewright.xml" "$data/icons/hicolor/256x256/apps/framewright.png" "$HOME/.local/bin/framewright"
if [ "$1" != "--remove" ]; then
  mkdir -p "$to" "$data/applications" "$data/mime/packages" "$data/icons/hicolor/256x256/apps" "$HOME/.local/bin"
  cp -R "$here/app/." "$to/"
  sed "s|@PROGRAM@|\"$to/Framewright\"|" "$here/desktop/framewright.desktop" > "$data/applications/framewright.desktop"
  cp "$here/desktop/framewright.xml" "$data/mime/packages/"
  cp "$here/desktop/framewright.png" "$data/icons/hicolor/256x256/apps/"
  ln -sf "$to/Framewright" "$HOME/.local/bin/framewright"
fi
update-mime-database "$data/mime" 2>/dev/null || true
update-desktop-database "$data/applications" 2>/dev/null || true
if [ "$1" = "--remove" ]; then echo "Framewright is removed. Your projects and settings are still there."; else echo "Framewright is installed. You find it in the menu of your desktop."; fi
