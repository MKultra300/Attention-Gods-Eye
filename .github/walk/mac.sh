# For walk.sh and renew.sh, on a throwaway Mac with Chrome: pictures into the log, and one click on the icon in the Dock.
t="$RUNNER_TEMP"; mkdir -p "$t/pics"
# Nobody has opened Chrome on this machine yet, and macOS would ask first. Somebody who uses Chrome answered that long ago.
xattr -dr com.apple.quarantine "/Applications/Google Chrome.app" || true

show() { # a picture goes into the log as letters, small enough to read back
  sips -s format jpeg -s formatOptions 60 -Z 1100 "$t/pics/$1.png" --out "$t/pics/$1.jpg" > /dev/null
  echo "@@pic $1"; base64 -b 20000 -i "$t/pics/$1.jpg"; echo "@@end"
}

press() { # as on every later day: Chrome is closed, then one click on the icon in the Dock, and the page of the app has to come
  local since name n how="A click on the icon in the Dock"
  pkill -x "Google Chrome" || true; sleep 4; since="$(date +%s)"; name="$(basename "$HOME"/Applications/Att*.app .app)"
  perl -e 'alarm 20; exec @ARGV' osascript -e 'on run a' -e 'tell application "System Events" to tell process "Dock" to click (first UI element of list 1 whose name is item 1 of a)' -e 'end run' "$name" ||
    { how="Opening the icon, because this machine lets nobody click"; open "$HOME/Applications/$name.app"; }
  sleep 16; screencapture -x "$t/pics/dock.png" # Chrome writes down where it was only every ten seconds or so
  cp "$HOME/Library/Application Support/Google/Chrome/Default/History" "$t/history.db"
  n="$(sqlite3 "$t/history.db" "SELECT count(*) FROM visits v JOIN urls u ON u.id = v.url WHERE u.url LIKE 'http://127.0.0.1:8728/%' AND v.from_visit = 0 AND v.visit_time > ($since + 11644473600) * 1000000")"
  echo "$how opened the page of the app $n times." | tee "$t/pressed.txt"
  [ "$n" -ge 1 ]
}
