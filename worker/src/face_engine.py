from dataclasses import dataclass
import gc
import hashlib
import io
import logging
import os
import threading
import time
from typing import Optional

import numpy as np
import onnxruntime as ort
from PIL import Image

from .config import WorkerSettings

logger = logging.getLogger(__name__)

MIN_FACE_DET_SCORE = 0.62
MIN_FACE_SIZE_PX = 28
MAX_FACE_INPUT_EDGE = 1280


@dataclass
class DetectedFace:
    bbox: list[float]  # [x1, y1, x2, y2] in original frame coordinates
    det_score: float
    embedding: list[float]  # 512d L2-normalized vector
    face_thumb_rel: str
    face_thumb_webp_bytes: bytes


def resolve_ort_providers(device: str) -> list[str]:
    avail = set(ort.get_available_providers())
    if device in ("auto", "cuda", "gpu") and "CUDAExecutionProvider" in avail:
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    if device in ("auto", "dml", "directml") and "DmlExecutionProvider" in avail:
        return ["DmlExecutionProvider", "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


class FaceEngine:
    """
    100% local face detection + 512d ArcFace recognition via InsightFace (ONNX).
    Loads only detection + recognition modules to minimize NAS RAM usage.
    """

    def __init__(self, settings: WorkerSettings) -> None:
        self.settings = settings
        self._lock = threading.RLock()
        self._app = None
        self._last_used: float = 0.0
        os.makedirs(self.settings.models_dir, exist_ok=True)
        os.makedirs(self.settings.faces_dir, exist_ok=True)

    @property
    def is_loaded(self) -> bool:
        return self._app is not None

    def _ensure_loaded(self):
        if self._app is None:
            from insightface.app import FaceAnalysis

            # InsightFace does not disable enable_mem_pattern, which crashes on DirectML.
            # Use CUDA if available, otherwise fast multi-core CPUExecutionProvider.
            all_providers = resolve_ort_providers(self.settings.device)
            providers = [p for p in all_providers if p != "DmlExecutionProvider"] or [
                "CPUExecutionProvider"
            ]
            logger.info(
                "Loading InsightFace (%s) with providers=%s...",
                self.settings.face_model_pack,
                providers,
            )
            app = FaceAnalysis(
                name=self.settings.face_model_pack,
                root=self.settings.models_dir,
                providers=providers,
                allowed_modules=["detection", "recognition"],
            )
            ctx_id = 0 if "CUDAExecutionProvider" in providers else -1
            app.prepare(ctx_id=ctx_id, det_size=(640, 640))
            self._app = app
            logger.info("InsightFace ready.")
        self._last_used = time.monotonic()
        return self._app

    @staticmethod
    def _crop_face_webp(img: Image.Image, bbox: list[float], size: int = 160) -> bytes:
        w, h = img.size
        x1, y1, x2, y2 = bbox
        bw = max(1.0, x2 - x1)
        bh = max(1.0, y2 - y1)
        pad_x = bw * 0.28
        pad_y = bh * 0.30
        cx1 = max(0, int(x1 - pad_x))
        cy1 = max(0, int(y1 - pad_y))
        cx2 = min(w, int(x2 + pad_x))
        cy2 = min(h, int(y2 + pad_y))
        crop = img.crop((cx1, cy1, cx2, cy2)).convert("RGB")
        crop.thumbnail((size, size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        crop.save(buf, format="WEBP", quality=82, method=4)
        return buf.getvalue()

    def detect_faces(
        self,
        img: Image.Image,
        media_key: str,
        save_to_disk: bool = True,
    ) -> list[DetectedFace]:
        if not self.settings.enable_faces:
            return []

        with self._lock:
            app = self._ensure_loaded()
            rgb = img.convert("RGB")
            orig_w, orig_h = rgb.size
            scale = 1.0
            if max(orig_w, orig_h) > MAX_FACE_INPUT_EDGE:
                scale = MAX_FACE_INPUT_EDGE / float(max(orig_w, orig_h))
                resized = rgb.resize(
                    (max(1, int(orig_w * scale)), max(1, int(orig_h * scale))),
                    Image.Resampling.BILINEAR,
                )
            else:
                resized = rgb

            # InsightFace expects BGR numpy array
            bgr = np.asarray(resized)[:, :, ::-1].copy()
            raw_faces = app.get(bgr)
            if not raw_faces:
                return []

            results: list[DetectedFace] = []
            for idx, f in enumerate(raw_faces):
                det_score = float(getattr(f, "det_score", 0.0))
                if det_score < MIN_FACE_DET_SCORE:
                    continue
                emb = getattr(f, "normed_embedding", None)
                if emb is None:
                    raw_emb = getattr(f, "embedding", None)
                    if raw_emb is None:
                        continue
                    arr = np.asarray(raw_emb, dtype=np.float32)
                    emb = arr / np.clip(np.linalg.norm(arr), 1e-12, None)
                else:
                    emb = np.asarray(emb, dtype=np.float32)

                bbox_scaled = [float(v) / scale for v in f.bbox.tolist()]
                if (bbox_scaled[2] - bbox_scaled[0]) < MIN_FACE_SIZE_PX or (
                    bbox_scaled[3] - bbox_scaled[1]
                ) < MIN_FACE_SIZE_PX:
                    continue

                webp_bytes = self._crop_face_webp(rgb, bbox_scaled)
                digest = hashlib.md5(f"{media_key}:face:{idx}".encode("utf-8")).hexdigest()
                rel_path = f"{digest[:2]}/{digest}.webp"

                if save_to_disk:
                    abs_path = os.path.join(self.settings.faces_dir, digest[:2], f"{digest}.webp")
                    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
                    with open(abs_path, "wb") as out_f:
                        out_f.write(webp_bytes)

                results.append(
                    DetectedFace(
                        bbox=[round(v, 1) for v in bbox_scaled],
                        det_score=round(det_score, 4),
                        embedding=emb.tolist(),
                        face_thumb_rel=rel_path,
                        face_thumb_webp_bytes=webp_bytes,
                    )
                )
            return results

    def unload_if_idle(self) -> None:
        timeout = self.settings.idle_unload_seconds
        if timeout <= 0:
            return
        now = time.monotonic()
        unloaded = False
        with self._lock:
            if self._app is not None and (now - self._last_used) > timeout:
                self._app = None
                unloaded = True
                logger.info("Unloaded idle InsightFace engine to free NAS RAM.")
        if unloaded:
            gc.collect()
