"""Take the numbers of the face finder out of its published file. Needed only when another version of the model is taken.

    curl -L -o yunet.onnx https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx
    uv run --no-project --with onnx --with numpy python tools/make_faces.py yunet.onnx assets/faces/yunet.npz
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

SHA = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"  # face_detection_yunet_2023mar.onnx, 232,589 bytes, read on 28 December 2026


def main(src: str, out: str) -> None:
    import numpy as np
    import onnx
    from onnx import numpy_helper
    data = Path(src).read_bytes()
    if (got := hashlib.sha256(data).hexdigest()) != SHA:
        raise SystemExit(f"This is another file than the one that was checked: {got}")
    g = onnx.load_from_string(data).graph
    w = {i.name: numpy_helper.to_array(i) for i in g.initializer}
    layers = [n for n in g.node if n.op_type == "Conv"]
    if len(layers) != 53:
        raise SystemExit(f"Expected 53 layers, found {len(layers)}")
    np.savez(out, **{f"{k}{i:02d}": w[n.input[1 + (k == "b")]].astype(np.float32) for i, n in enumerate(layers) for k in "wb"})
    print(f"{len(layers)} layers written to {out}")


if __name__ == "__main__":
    main(*sys.argv[1:])
