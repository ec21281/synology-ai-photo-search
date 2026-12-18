from dataclasses import dataclass
import os


@dataclass(frozen=True)
class AppSettings:
    database_url: str
    ml_worker_url: str
    photos_root: str
    data_dir: str
    app_password: str
    ingest_api_key: str
    static_dir: str

    @property
    def thumbnails_dir(self) -> str:
        return os.path.join(self.data_dir, "thumbnails")

    @property
    def faces_dir(self) -> str:
        return os.path.join(self.data_dir, "faces")


def load_settings() -> AppSettings:
    return AppSettings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql://photoai:photoai@db:5432/photoai"
        ),
        ml_worker_url=os.environ.get("ML_WORKER_URL", "http://ml-worker:8001").rstrip("/"),
        photos_root=os.environ.get("PHOTOS_ROOT", "/photos"),
        data_dir=os.environ.get("DATA_DIR", "/data"),
        app_password=os.environ.get("APP_PASSWORD", "").strip(),
        ingest_api_key=os.environ.get("INGEST_API_KEY", "").strip(),
        static_dir=os.environ.get("STATIC_DIR", "/app/static"),
    )


settings = load_settings()
