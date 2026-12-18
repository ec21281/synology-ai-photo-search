import gc
import logging
import threading
import time
from typing import Any, Optional

import numpy as np
from PIL import Image

from .config import WorkerSettings

logger = logging.getLogger(__name__)

MAX_OCR_EDGE = 1600
MIN_OCR_SCORE = 0.45


class KoreanOcrEngine:
    """
    100% local Korean + English OCR powered by RapidOCR (ONNX Runtime).
    Supports automatic idle unloading to conserve NAS RAM.
    """

    def __init__(self, settings: WorkerSettings) -> None:
        self.settings = settings
        self._lock = threading.RLock()
        self._engine: Any = None
        self._last_used: float = 0.0

    @property
    def is_loaded(self) -> bool:
        return self._engine is not None

    def _ensure_loaded(self) -> Any:
        if self._engine is None:
            from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR

            logger.info("Loading RapidOCR (Korean PP-OCRv4 ONNX) model...")
            self._engine = RapidOCR(
                params={
                    "Rec.engine_type": EngineType.ONNXRUNTIME,
                    "Rec.lang_type": LangRec.KOREAN,
                    "Rec.model_type": ModelType.MOBILE,
                    "Rec.ocr_version": OCRVersion.PPOCRV4,
                }
            )
            logger.info("RapidOCR (Korean) ready.")
        self._last_used = time.monotonic()
        return self._engine

    def extract_text(self, img: Image.Image) -> tuple[str, list[dict[str, Any]]]:
        if not self.settings.enable_ocr:
            return "", []

        with self._lock:
            engine = self._ensure_loaded()
            rgb = img.convert("RGB")
            if max(rgb.size) > MAX_OCR_EDGE:
                rgb = rgb.copy()
                rgb.thumbnail((MAX_OCR_EDGE, MAX_OCR_EDGE), Image.Resampling.LANCZOS)

            arr = np.asarray(rgb)
            raw_out = engine(arr)

            blocks: list[dict[str, Any]] = []
            texts: list[str] = []

            # RapidOCR v3 returns RapidOCROutput with .txts / .scores / .boxes
            if raw_out is not None and hasattr(raw_out, "txts"):
                txts = raw_out.txts or ()
                scores = raw_out.scores or ()
                boxes = raw_out.boxes if getattr(raw_out, "boxes", None) is not None else []
                for idx, txt in enumerate(txts):
                    score = float(scores[idx]) if idx < len(scores) else 1.0
                    cleaned = str(txt).strip()
                    if not cleaned or score < MIN_OCR_SCORE:
                        continue
                    box_coords = (
                        np.asarray(boxes[idx]).tolist() if idx < len(boxes) else None
                    )
                    texts.append(cleaned)
                    blocks.append({"text": cleaned, "score": round(score, 3), "box": box_coords})
            elif isinstance(raw_out, tuple) and raw_out[0]:
                # Fallback for rapidocr_onnxruntime tuple format: ([[box, text, score], ...], elapse)
                for item in raw_out[0]:
                    if len(item) < 3:
                        continue
                    box, txt, score = item[0], str(item[1]).strip(), float(item[2])
                    if not txt or score < MIN_OCR_SCORE:
                        continue
                    texts.append(txt)
                    blocks.append(
                        {
                            "text": txt,
                            "score": round(score, 3),
                            "box": np.asarray(box).tolist(),
                        }
                    )

            return "\n".join(texts), blocks

    def unload_if_idle(self) -> None:
        timeout = self.settings.idle_unload_seconds
        if timeout <= 0:
            return
        now = time.monotonic()
        unloaded = False
        with self._lock:
            if self._engine is not None and (now - self._last_used) > timeout:
                self._engine = None
                unloaded = True
                logger.info("Unloaded idle RapidOCR engine to free NAS RAM.")
        if unloaded:
            gc.collect()
