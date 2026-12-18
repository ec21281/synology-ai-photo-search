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


@dataclass(frozen=True)
class WorkerSettings:
    database_url: str
    photos_root: str
    data_dir: str
    model_repo: str
    model_precision: str
    omp_num_threads: int
    idle_unload_seconds: int
    scan_interval_seconds: int
    index_schedule_window: str
    video_keyframe_interval_sec: float
    video_max_keyframes: int

    @property
    def thumbnails_dir(self) -> str:
        return os.path.join(self.data_dir, "thumbnails")

    @property
    def models_dir(self) -> str:
        return os.path.join(self.data_dir, "models")

    @property
    def model_version(self) -> str:
        return f"{self.model_repo}@{self.model_precision}"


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
    )


settings = load_settings()
