#!/bin/bash
# On a throwaway Mac: the app with the drawing of the main version, then with this one, in its folder and in the Dock, beside apps of the Mac's own.
set -eu
t="$RUNNER_TEMP"; there="$t/there"; here="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$here"; mkdir -p "$there/app/packaging"; cp VERSION "$there/app/"
git fetch -q --depth=1 origin main; git show FETCH_HEAD:packaging/icon.icns > "$there/app/packaging/icon.icns"
python3 .github/icon/put.py "$there"
for x in Calculator Chess Maps; do cp -R "/System/Applications/$x.app" "$HOME/Applications/"; done
app="$(ls -d "$HOME/Applications/Att"*.app)"
tile() { echo "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>$1</string><key>_CFURLStringType</key><integer>0</integer></dict></dict></dict>"; }
defaults write com.apple.dock persistent-apps -array "$(tile /System/Applications/Mail.app)" "$(tile /System/Applications/Maps.app)" "$(tile "$app")" "$(tile /System/Applications/Calculator.app)" "$(tile "/System/Applications/System Settings.app")"
defaults write com.apple.dock tilesize -int 96
defaults write com.apple.dock autohide -bool false
killall Dock; sleep 20
screencapture -x "$t/screen.png"
w="$(sips -g pixelWidth "$t/screen.png" | awk '/pixelWidth/ {print $2}')"; h="$(sips -g pixelHeight "$t/screen.png" | awk '/pixelHeight/ {print $2}')"
echo "::notice title=size::$w x $h"
dock() { screencapture -x -R"$((w / 2 - 480)),$((h - 130)),960,130" "$t/$1.png"; }
dock before
cp packaging/icon.icns "$there/app/packaging/icon.icns"; python3 .github/icon/put.py "$there"
sleep 15; dock after
open -R "$app"; sleep 3
perl -e 'alarm 25; exec @ARGV' osascript -e 'tell application "Finder"' -e 'activate' -e 'set bounds of front window to {160, 90, 960, 590}' -e 'set current view of front window to icon view' \
  -e 'delay 1' -e 'tell icon view options of front window to set icon size to 128' -e 'set selection to {}' -e 'end tell' || echo "::notice title=arranged::The Finder did not let itself be arranged."
sleep 25; screencapture -x -R"160,90,800,500" "$t/folder.png"
osascript -l JavaScript .github/icon/draw.js "$t/drawn.png" 256 "$app" "$HOME/Applications/Calculator.app" "$HOME/Applications/Maps.app"
killall Dock; sleep 15; dock again
sips -Z 1100 "$t/screen.png" > /dev/null
