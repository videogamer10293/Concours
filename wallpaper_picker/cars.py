"""Finds the car in a picture, so that it can be in the middle of the screen.

This is a small ready-made detector (YOLOX-Tiny, see "cars LICENSE.txt"). It runs on the processor, on this computer,
and has nothing to do with the optional AI model. If it does not work here, the app does without it.
"""

from __future__ import annotations

import threading
import traceback
from pathlib import Path

from PIL import Image

FILE = Path(__file__).with_name("cars.onnx")
SIDE = 416             # pixels: the detector looks at a square of this size
GRIDS = 8, 16, 32      # it divides that in cells of these sizes, and says for each of them what is there
KINDS = 2, 5, 7        # car, bus and truck, which it also calls some race cars and vans
SURE = 0.3
THREADS = 2            # more would make it faster, and the rest of the computer slower


class Cars:
    def __init__(self, file: Path = FILE):
        self.file = file
        self.lock = threading.Lock()
        self.broken = False
        self.detector = None

    def find(self, picture: Image.Image) -> tuple[float, float, float, float] | None:
        """The main car: left, top, right and bottom, as shares of the width and height. None if there is no car to be seen."""
        if self.broken:
            return None
        try:
            with self.lock:
                self.detector = self.detector or self._load()
            return self._look(picture)
        except Exception:  # such as a processor or Windows that is too old for it
            traceback.print_exc()
            self.broken = True
            return None

    def _load(self):
        import onnxruntime  # only now, because it takes a moment and is not always needed
        onnxruntime.disable_telemetry_events()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = THREADS
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")  # do not keep the processor busy in between
        return onnxruntime.InferenceSession(str(self.file), options, providers=["CPUExecutionProvider"])

    def _look(self, picture: Image.Image) -> tuple[float, float, float, float] | None:
        import numpy as np
        scale = SIDE / max(picture.size)
        size = [max(1, round(side * scale)) for side in picture.size]
        square = Image.new("RGB", (SIDE, SIDE), (114, 114, 114))
        square.paste(picture.convert("RGB").resize(size, Image.BILINEAR))
        pixels = np.asarray(square, np.float32)[:, :, ::-1].transpose(2, 0, 1)[None]  # blue first
        found = self.detector.run(None, {"images": np.ascontiguousarray(pixels)})[0][0]

        cells = [(x, y, side) for side in GRIDS for y in range(SIDE // side) for x in range(SIDE // side)]
        x, y, side = np.array(cells, np.float32).T
        middle = np.stack([(found[:, 0] + x) * side, (found[:, 1] + y) * side], 1)
        half = np.exp(found[:, 2:4]) * side[:, None] / 2
        boxes = np.concatenate([(middle - half) / size, (middle + half) / size], 1).clip(0, 1)
        sure = found[:, 4] * found[:, [5 + kind for kind in KINDS]].max(1)
        area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
        best = int(np.where(sure > SURE, sure * np.sqrt(area), 0).argmax())  # the main one is large and clear
        return tuple(float(side) for side in boxes[best]) if sure[best] > SURE and area[best] > 0 else None
