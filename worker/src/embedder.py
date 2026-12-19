import gc
import logging
import os
import threading
import time
from typing import Optional

from huggingface_hub import HfApi, hf_hub_download
import numpy as np
import onnxruntime as ort
from PIL import Image
from tokenizers import Tokenizer

from .config import WorkerSettings
from .face_engine import resolve_ort_providers

logger = logging.getLogger(__name__)

IMAGE_SIZE = 256
MAX_TEXT_LENGTH = 64


def _l2_normalize(vec: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(vec, axis=-1, keepdims=True)
    return vec / np.clip(norm, 1e-12, None)


class Siglip2Embedder:
    """
    Lightweight ONNX Runtime wrapper for SigLIP 2 (vision + text encoders).
    - Zero PyTorch dependency (ideal for 8GB RAM Synology NAS).
    - Supports automatic idle unloading to reclaim RAM when NAS is idle.
    - Handles multilingual queries (Korean + English) natively via Gemma tokenizer.
    """

    def __init__(self, settings: WorkerSettings) -> None:
        self.settings = settings
        self._lock = threading.RLock()
        self._repo_files: Optional[set[str]] = None

        self._vision_session: Optional[ort.InferenceSession] = None
        self._text_session: Optional[ort.InferenceSession] = None
        self._tokenizer: Optional[Tokenizer] = None

        self._last_vision_used: float = 0.0
        self._last_text_used: float = 0.0

        os.makedirs(self.settings.models_dir, exist_ok=True)

    @property
    def is_vision_loaded(self) -> bool:
        return self._vision_session is not None

    @property
    def is_text_loaded(self) -> bool:
        return self._text_session is not None

    def _get_repo_files(self) -> set[str]:
        if self._repo_files is None:
            api = HfApi()
            files = api.list_repo_files(repo_id=self.settings.model_repo)
            self._repo_files = set(files)
        return self._repo_files

    def _candidate_onnx_names(self, prefix: str) -> list[str]:
        precision = self.settings.model_precision
        ordered: list[str] = []
        if precision == "int8":
            ordered.extend(
                [
                    f"onnx/{prefix}_int8.onnx",
                    f"onnx/{prefix}_quantized.onnx",
                    f"onnx/{prefix}_q4.onnx",
                    f"onnx/{prefix}_fp16.onnx",
                    f"onnx/{prefix}.onnx",
                ]
            )
        elif precision == "fp16":
            ordered.extend(
                [
                    f"onnx/{prefix}_fp16.onnx",
                    f"onnx/{prefix}.onnx",
                    f"onnx/{prefix}_int8.onnx",
                ]
            )
        else:
            ordered.extend(
                [
                    f"onnx/{prefix}.onnx",
                    f"onnx/{prefix}_fp16.onnx",
                    f"onnx/{prefix}_int8.onnx",
                ]
            )
        # Fallback if files live in repository root
        ordered.extend([f"{prefix}_{precision}.onnx", f"{prefix}.onnx"])
        return ordered

    def _download_onnx_with_external_data(self, prefix: str) -> str:
        repo_files = self._get_repo_files()
        selected: Optional[str] = None
        for candidate in self._candidate_onnx_names(prefix):
            if candidate in repo_files:
                selected = candidate
                break

        if not selected:
            raise FileNotFoundError(
                f"No ONNX file found for '{prefix}' in {self.settings.model_repo}"
            )

        logger.info("Downloading/loading ONNX model: %s (%s)", selected, self.settings.model_repo)
        local_model_path = hf_hub_download(
            repo_id=self.settings.model_repo,
            filename=selected,
            cache_dir=self.settings.models_dir,
        )

        # Download external weight shards if present (e.g. .onnx_data)
        external_data = f"{selected}_data"
        if external_data in repo_files:
            hf_hub_download(
                repo_id=self.settings.model_repo,
                filename=external_data,
                cache_dir=self.settings.models_dir,
            )

        return local_model_path

    def _build_session_options(self, providers: list[str]) -> ort.SessionOptions:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = self.settings.omp_num_threads
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if "DmlExecutionProvider" in providers:
            opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            opts.enable_mem_pattern = False
        else:
            opts.enable_mem_pattern = True
        return opts

    def _ensure_vision_loaded(self) -> ort.InferenceSession:
        if self._vision_session is None:
            model_path = self._download_onnx_with_external_data("vision_model")
            providers = resolve_ort_providers(self.settings.device)
            self._vision_session = ort.InferenceSession(
                model_path,
                sess_options=self._build_session_options(providers),
                providers=providers,
            )
            logger.info("SigLIP 2 vision session ready (providers=%s).", providers)
        self._last_vision_used = time.monotonic()
        return self._vision_session

    def _ensure_text_loaded(self) -> tuple[ort.InferenceSession, Tokenizer]:
        if self._tokenizer is None:
            tok_path = hf_hub_download(
                repo_id=self.settings.model_repo,
                filename="tokenizer.json",
                cache_dir=self.settings.models_dir,
            )
            tokenizer = Tokenizer.from_file(tok_path)
            pad_id = tokenizer.token_to_id("<pad>")
            if pad_id is None:
                pad_id = 0
            tokenizer.enable_truncation(max_length=MAX_TEXT_LENGTH)
            tokenizer.enable_padding(
                length=MAX_TEXT_LENGTH, pad_id=pad_id, pad_token="<pad>"
            )
            self._tokenizer = tokenizer

        if self._text_session is None:
            model_path = self._download_onnx_with_external_data("text_model")
            providers = resolve_ort_providers(self.settings.device)
            self._text_session = ort.InferenceSession(
                model_path,
                sess_options=self._build_session_options(providers),
                providers=providers,
            )
            logger.info("SigLIP 2 text session ready.")

        self._last_text_used = time.monotonic()
        return self._text_session, self._tokenizer

    @staticmethod
    def _preprocess_image(img: Image.Image) -> np.ndarray:
        rgb = img.convert("RGB").resize(
            (IMAGE_SIZE, IMAGE_SIZE), Image.Resampling.BILINEAR
        )
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
        arr = (arr - 0.5) / 0.5
        arr = np.transpose(arr, (2, 0, 1))
        return np.expand_dims(arr, axis=0)

    @staticmethod
    def _extract_embedding_output(
        outputs: list[np.ndarray], output_names: list[str], preferred_names: tuple[str, ...]
    ) -> np.ndarray:
        for pref in preferred_names:
            if pref in output_names:
                return outputs[output_names.index(pref)]
        return outputs[0]

    def encode_image(self, img: Image.Image) -> list[float]:
        with self._lock:
            session = self._ensure_vision_loaded()
            pixel_values = self._preprocess_image(img)
            input_name = session.get_inputs()[0].name
            output_names = [o.name for o in session.get_outputs()]
            raw_outputs = session.run(output_names, {input_name: pixel_values})
            embeds = self._extract_embedding_output(
                raw_outputs, output_names, ("image_embeds", "pooler_output")
            )
            vec = _l2_normalize(np.asarray(embeds, dtype=np.float32))[0]
            return vec.tolist()

    def encode_text(self, text: str) -> list[float]:
        with self._lock:
            session, tokenizer = self._ensure_text_loaded()
            # SigLIP 2 recommends lowercased input; Korean characters are unaffected.
            normalized_text = text.strip().lower()
            encoded = tokenizer.encode(normalized_text)
            input_ids = np.array([encoded.ids], dtype=np.int64)

            feeds: dict[str, np.ndarray] = {}
            for inp in session.get_inputs():
                if "attention_mask" in inp.name:
                    feeds[inp.name] = np.array([encoded.attention_mask], dtype=np.int64)
                else:
                    feeds[inp.name] = input_ids

            output_names = [o.name for o in session.get_outputs()]
            raw_outputs = session.run(output_names, feeds)
            embeds = self._extract_embedding_output(
                raw_outputs, output_names, ("text_embeds", "pooler_output")
            )
            vec = _l2_normalize(np.asarray(embeds, dtype=np.float32))[0]
            return vec.tolist()

    def unload_if_idle(self) -> None:
        timeout = self.settings.idle_unload_seconds
        if timeout <= 0:
            return
        now = time.monotonic()
        unloaded = False
        with self._lock:
            if self._vision_session is not None and (now - self._last_vision_used) > timeout:
                self._vision_session = None
                unloaded = True
                logger.info("Unloaded idle SigLIP 2 vision session to free NAS RAM.")
            if self._text_session is not None and (now - self._last_text_used) > timeout:
                self._text_session = None
                unloaded = True
                logger.info("Unloaded idle SigLIP 2 text session to free NAS RAM.")
        if unloaded:
            gc.collect()
