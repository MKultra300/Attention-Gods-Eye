#!/bin/bash
# On a throwaway Mac: the app in its folder and in the Dock, beside apps of the Mac's own.
# What it does not try again: a Dock keeps the old drawing of an app after an update, whatever the installer does, until the app is taken out of it and put in again (seen on macOS 26.7.3 on 30 December 2026).
set -eu
t="$RUNNER_TEMP"; there="$t/there"; cd "$(dirname "$0")/../.."
mkdir -p "$there/app/packaging"; cp VERSION "$there/app/"; cp packaging/icon.icns "$there/app/packaging/"
python3 .github/icon/put.py "$there"
for x in Calculator Chess Maps; do cp -R "/System/Applications/$x.app" "$HOME/Applications/"; done
app="$(ls -d "$HOME/Applications/Att"*.app)"
osascript -l JavaScript .github/icon/draw.js "$t/drawn.png" 256 "$app" "$HOME/Applications/Calculator.app" "$HOME/Applications/Maps.app"
tile() { echo "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>$1</string><key>_CFURLStringType</key><integer>0</integer></dict></dict></dict>"; }
defaults write com.apple.dock persistent-apps -array "$(tile /System/Applications/Mail.app)" "$(tile /System/Applications/Maps.app)" "$(tile "$app")" "$(tile /System/Applications/Calculator.app)" "$(tile "/System/Applications/System Settings.app")"
defaults write com.apple.dock tilesize -int 96
killall Dock; open -R "$app"; sleep 4
perl -e 'alarm 25; exec @ARGV' osascript -e 'tell application "Finder"' -e 'activate' -e 'set bounds of front window to {60, 60, 860, 460}' -e 'set current view of front window to icon view' \
  -e 'set selection to {}' -e 'end tell' || echo "::notice title=arranged::The Finder did not let itself be arranged."
sleep 12; screencapture -x "$t/screen.png"
w="$(sips -g pixelWidth "$t/screen.png" | awk '/pixelWidth/ {print $2}')"; h="$(sips -g pixelHeight "$t/screen.png" | awk '/pixelHeight/ {print $2}')"
screencapture -x -R"60,60,800,400" "$t/folder.png"
screencapture -x -R"$((w / 2 - 480)),$((h - 130)),960,130" "$t/dock.png"
