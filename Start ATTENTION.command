#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
export PYTHONDONTWRITEBYTECODE=1
exec python3 server.py --open --data "Private studio"
