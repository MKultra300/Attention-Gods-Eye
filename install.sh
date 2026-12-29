#!/bin/bash
# Puts Attention God’s Eye on this Mac or Linux computer, or brings the newest version over the one that is there.
#
#   curl -fsSL https://raw.githubusercontent.com/MKultra300/attention-gods-eye/claude/nifty-volta-erbb4d/install.sh | bash
#
# From a downloaded copy of the program:   bash install.sh
# Take the program away, your work stays:  bash install.sh --remove
#
# Nothing here needs an administrator. This half brings Python, checked against the sums below, and the program itself.
# gateway/install.py does the rest and says what it does.
set -eu

REPO=MKultra300/attention-gods-eye
REF=claude/nifty-volta-erbb4d
PYTHON=3.13.18
BUILD=20261215

fail() {
  printf '\n%s\n' "$1" >&2
  exit 1
}

checksum() {
  if [ ! -f "$1" ]; then
    echo none
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | cut -d ' ' -f 1
  else
    sha256sum "$1" | cut -d ' ' -f 1
  fi
}

# fetch <address> <file> [more for curl]
fetch() {
  from="$1" to="$2" tries=0
  shift 2
  if [ -t 2 ]; then set -- -# "$@"; else set -- -sS "$@"; fi
  until curl -fL --proto '=https' --connect-timeout 30 "$@" -o "$to" "$from" </dev/null; do
    tries=$((tries + 1))
    [ "$tries" -lt 5 ] || fail "The download does not get through. Check the internet connection, then run the same line again: it goes on where it was."
    sleep $((tries * 3))
  done
}

main() {
  [ -z "${SUDO_USER:-}" ] || fail "Run this without sudo. The app belongs to you alone and needs no administrator."
  case "$(uname -s)" in
    Darwin)
      root="$HOME/Library/Application Support/attention-gods-eye"
      # uname says x86_64 in a Terminal that runs under Rosetta. This asks the chip itself.
      [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = 1 ] || fail "This Mac has an Intel processor. The app needs a Mac with an Apple chip (M1 or newer)."
      build=aarch64-apple-darwin sum=d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8
      ;;
    Linux)
      root="${XDG_DATA_HOME:-$HOME/.local/share}/attention-gods-eye"
      case "$(uname -m)" in
        x86_64 | amd64) build=x86_64-unknown-linux-gnu sum=ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7 ;;
        aarch64 | arm64) build=aarch64-unknown-linux-gnu sum=6ba18019c976442543df14609e3c8d32943a85dff417900cea3fc9290a61748d ;;
        *) fail "The app needs a 64-bit computer with an Intel, AMD or ARM processor." ;;
      esac
      ;;
    *) fail "The app runs on Macs with an Apple chip and on Linux. On Windows, run the same line inside WSL 2." ;;
  esac
  root="${ATTN_ROOT:-$root}" # when the app renews itself, it says where it is
  command -v curl >/dev/null 2>&1 || fail "This needs the program curl. Install it, then run the same line again."

  python="$root/parts/python-$PYTHON-$BUILD"
  if ! "$python/bin/python3" -I -c 'import ssl, sqlite3, venv' >/dev/null 2>&1 </dev/null; then
    echo "Bringing Python $PYTHON."
    archive="$root/parts/.get-python-$PYTHON-$BUILD.tar.gz"
    address="https://github.com/astral-sh/python-build-standalone/releases/download/$BUILD/cpython-$PYTHON%2B$BUILD-$build-install_only_stripped.tar.gz"
    mkdir -p "$root/parts"
    [ "$(checksum "$archive")" = "$sum" ] || fetch "$address" "$archive" -C -
    if [ "$(checksum "$archive")" != "$sum" ]; then # what an earlier try left was damaged: once more from the beginning
      rm -f "$archive"
      fetch "$address" "$archive"
    fi
    [ "$(checksum "$archive")" = "$sum" ] || fail "The Python that arrived differs from the one this app was tested with, so it was not used."
    rm -rf "$python" "$root/parts/.new-python"
    mkdir "$root/parts/.new-python"
    tar -xzf "$archive" -C "$root/parts/.new-python"
    mv "$root/parts/.new-python/python" "$python"
    rm -rf "$root/parts/.new-python" "$archive"
  fi

  # The program: beside this file, or the one that is installed when it is only taken away, or fetched.
  source='' fetched=''
  if [ -f "${BASH_SOURCE[0]:-}" ]; then source="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; fi
  if [ ! -f "$source/gateway/install.py" ] && [ "${1:-}" = --remove ]; then source="$root/app"; fi
  if [ ! -f "$source/gateway/install.py" ]; then
    echo "Bringing the program."
    fetched="$root/.source"
    rm -rf "$fetched"
    mkdir -p "$fetched"
    fetch "https://codeload.github.com/$REPO/tar.gz/refs/heads/$REF" "$fetched/program.tar.gz"
    mkdir "$fetched/program"
    tar -xzf "$fetched/program.tar.gz" -C "$fetched/program" --strip-components 1
    source="$fetched/program"
  fi

  status=0
  PYTHONPATH="$source" PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 "$python/bin/python3" -P -m gateway.install --source "$source" --root "$root" "$@" || status=$?
  if [ -n "$fetched" ]; then rm -rf "$fetched"; fi
  exit "$status"
}

main "$@"
