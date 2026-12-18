from dataclasses import dataclass
import os


IGNORED_DIR_NAMES = {
    "@eaDir",
    "#recycle",
    "@SynoResource",
    "@tmp",
    ".Thumbnails",
    ".thumbnails",
    ".git",
    "__pycache__",
}

IGNORED_FILE_PREFIXES = (
    "._",
    ".DS_Store",
    "Thumbs.db",
    "SYNOPHOTO_",
)

IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".heic",
    ".heif",
}

VIDEO_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".mkv",
    ".m4v",
    ".avi",
}


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class WorkerSettings:
    database_url: str
    photos_root: str
    data_dir: str
    model_repo: str
    model_precision: str
    face_model_pack: str
    enable_ocr: bool
    enable_faces: bool
    omp_num_threads: int
    idle_unload_seconds: int
    scan_interval_seconds: int
    index_schedule_window: str
    video_keyframe_interval_sec: float
    video_max_keyframes: int
    device: str

    @property
    def thumbnails_dir(self) -> str:
        return os.path.join(self.data_dir, "thumbnails")

    @property
    def faces_dir(self) -> str:
        return os.path.join(self.data_dir, "faces")

    @property
    def models_dir(self) -> str:
        return os.path.join(self.data_dir, "models")

    @property
    def model_version(self) -> str:
        flags = []
        if self.enable_ocr:
            flags.append("ocr")
        if self.enable_faces:
            flags.append(self.face_model_pack)
        suffix = "+".join(flags) if flags else "base"
        return f"{self.model_repo}@{self.model_precision}:v2:{suffix}"


def load_settings() -> WorkerSettings:
    return WorkerSettings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql://photoai:photoai@db:5432/photoai"
        ),
        photos_root=os.environ.get("PHOTOS_ROOT", "/photos"),
        data_dir=os.environ.get("DATA_DIR", "/data"),
        model_repo=os.environ.get(
            "SIGLIP_MODEL_REPO", "onnx-community/siglip2-base-patch16-256-ONNX"
        ),
        model_precision=os.environ.get("SIGLIP_PRECISION", "int8").lower(),
        face_model_pack=os.environ.get("FACE_MODEL_PACK", "buffalo_s").strip(),
        enable_ocr=_env_bool("ENABLE_OCR", True),
        enable_faces=_env_bool("ENABLE_FACES", True),
        omp_num_threads=max(1, int(os.environ.get("OMP_NUM_THREADS", "2"))),
        idle_unload_seconds=max(0, int(os.environ.get("IDLE_UNLOAD_SECONDS", "300"))),
        scan_interval_seconds=max(
            60, int(os.environ.get("SCAN_INTERVAL_SECONDS", "600"))
        ),
        index_schedule_window=os.environ.get("INDEX_SCHEDULE_WINDOW", "").strip(),
        video_keyframe_interval_sec=max(
            1.0, float(os.environ.get("VIDEO_KEYFRAME_INTERVAL_SEC", "4"))
        ),
        video_max_keyframes=max(1, int(os.environ.get("VIDEO_MAX_KEYFRAMES", "45"))),
        device=os.environ.get("ONNX_DEVICE", "cpu").strip().lower(),
    )


settings = load_settings()
