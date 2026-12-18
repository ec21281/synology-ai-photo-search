from contextlib import asynccontextmanager
import io
import logging
import threading
import time

from fastapi import FastAPI, File, HTTPException, UploadFile
from PIL import Image, ImageOps
from pydantic import BaseModel

from .clustering import cluster_unassigned_faces
from .config import settings
from .db import WorkerDB
from .embedder import Siglip2Embedder
from .face_engine import FaceEngine
from .ocr_engine import KoreanOcrEngine
from .scanner import MediaScanner

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

db = WorkerDB(settings.database_url)
embedder = Siglip2Embedder(settings)
ocr_engine = KoreanOcrEngine(settings)
face_engine = FaceEngine(settings)
scanner = MediaScanner(
    settings=settings,
    db=db,
    embedder=embedder,
    ocr_engine=ocr_engine,
    face_engine=face_engine,
)
_stop_event = threading.Event()


def _background_maintenance_loop() -> None:
    last_scan_ts = 0.0
    initial_delay = 15.0
    boot_ts = time.monotonic()

    while not _stop_event.is_set():
        now = time.monotonic()
        if (
            (now - boot_ts) >= initial_delay
            and (now - last_scan_ts) >= settings.scan_interval_seconds
        ):
            last_scan_ts = now
            scanner.trigger_scan_async(force=False)

        if not scanner.is_scanning:
            embedder.unload_if_idle()
            ocr_engine.unload_if_idle()
            face_engine.unload_if_idle()

        _stop_event.wait(timeout=30.0)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    worker_thread = threading.Thread(target=_background_maintenance_loop, daemon=True)
    worker_thread.start()
    logger.info("ML Worker started (model=%s)", settings.model_version)
    yield
    _stop_event.set()
    db.close()


app = FastAPI(title="Synology Photo AI - ML Worker", lifespan=lifespan)


class TextEmbedRequest(BaseModel):
    query: str


class ScanRequest(BaseModel):
    force: bool = True


@app.get("/health")
def health():
    return {"ok": True, **scanner.status_dict()}


@app.get("/status")
def status():
    return scanner.status_dict()


@app.post("/embed/text")
def embed_text(req: TextEmbedRequest):
    q = req.query.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Query text must not be empty.")
    vec = embedder.encode_text(q)
    return {"embedding": vec, "model_version": settings.model_version}


@app.post("/embed/image")
async def embed_image(file: UploadFile = File(...)):
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty image upload.")
    try:
        with Image.open(io.BytesIO(raw)) as img:
            rgb = ImageOps.exif_transpose(img).convert("RGB")
            vec = embedder.encode_image(rgb)
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Invalid image file: {exc}"
        ) from exc
    return {"embedding": vec, "model_version": settings.model_version}


@app.post("/scan")
def trigger_scan(req: ScanRequest):
    started = scanner.trigger_scan_async(force=req.force)
    return {
        "started": started,
        "already_running": scanner.is_scanning and not started,
        "status": scanner.status_dict(),
    }


@app.post("/cluster-faces")
def trigger_cluster_faces():
    result = cluster_unassigned_faces(db)
    return {"ok": True, **result}
