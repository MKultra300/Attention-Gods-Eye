"""say.py <folder> <picture> <most notes>: a picture as notes beside the change. GitHub takes ten notes from one step, with 4,096 letters each."""
import base64
import subprocess
import sys

png, most = f"{sys.argv[1]}/{sys.argv[2]}.png", int(sys.argv[3])
for q in range(90, 4, -6):
    subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", str(q), png, "--out", png + ".jpg"], check=True, capture_output=True)
    t = base64.b64encode(open(png + ".jpg", "rb").read()).decode()
    if len(t) <= most * 4000:
        break
p = [t[i:i + 4000] for i in range(0, len(t), 4000)]
for i, x in enumerate(p[:most]):
    print(f"::notice title={sys.argv[2]} {i + 1} of {len(p)}::{x}")
