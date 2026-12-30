#!/bin/bash
# Which way makes the Dock show a new drawing after an update? On a throwaway Mac.
set -eu
t="$RUNNER_TEMP"; there="$t/there"; cd "$(dirname "$0")/../.."
mkdir -p "$there/app/packaging"; git fetch -q --depth=1 origin main
git show FETCH_HEAD:packaging/icon.icns > "$there/app/packaging/icon.icns"; git show FETCH_HEAD:VERSION > "$there/app/VERSION"
printf '#!/bin/sh\nsleep 2\n' > "$there/open"; chmod +x "$there/open"
python3 .github/icon/renew.py "$there" old
tile() { echo "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>$1</string><key>_CFURLStringType</key><integer>0</integer></dict></dict></dict>"; }
fill() { defaults write com.apple.dock persistent-apps -array "$(tile /System/Applications/Mail.app)" "$(tile "$HOME/Applications/Eye A.app")" "$(tile "$HOME/Applications/Eye B.app")" "$(tile "$HOME/Applications/Eye C.app")" "$(tile "$HOME/Applications/Eye D.app")"; }
defaults write com.apple.dock tilesize -int 80; defaults write com.apple.dock show-recents -bool false; fill; killall Dock; sleep 12
screencapture -x "$t/screen.png"
w="$(sips -g pixelWidth "$t/screen.png" | awk '/pixelWidth/ {print $2}')"; h="$(sips -g pixelHeight "$t/screen.png" | awk '/pixelHeight/ {print $2}')"
dock() { screencapture -x -R"$((w / 2 - 400)),$((h - 115)),800,115" "$t/$1.png"; }
dock one
git show HEAD:packaging/icon.icns > "$there/app/packaging/icon.icns"; cp VERSION "$there/app/VERSION"; python3 .github/icon/renew.py "$there" new; sleep 12; dock two
for x in A B C D; do open "$HOME/Applications/Eye $x.app" || true; done; sleep 9; dock click
killall Dock; sleep 12; dock three
defaults write com.apple.dock persistent-apps -array; killall Dock; sleep 6; fill; killall Dock; sleep 12; dock four
c="$(getconf DARWIN_USER_CACHE_DIR)"; ls -la "$c" | grep -i "dock\|icon" || true
rm -rf "${c}com.apple.dock.iconcache"; killall Dock; sleep 12; dock five
