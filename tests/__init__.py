"""The tests take the video tool that lies in bin/ beside the program, when it is there, before any other, as the supervisor does."""
import os
from pathlib import Path

_BIN = Path(__file__).resolve().parents[1] / "bin"
if _BIN.is_dir() and str(_BIN) not in os.environ.get("PATH", "").split(os.pathsep):
    os.environ["PATH"] = f"{_BIN}{os.pathsep}{os.environ.get('PATH') or os.defpath}"
