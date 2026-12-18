import base64
from contextlib import asynccontextmanager
import io
import logging
import mimetypes
import os
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from pydantic import BaseModel, Field

from .auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    create_session_token,
    require_auth,
    require_ingest_key,
    verify_password,
    verify_session_token,
)
from .config import settings
from .db import AppDB
from .ml_client import ml_client

register_heif_opener()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

db = AppDB(settings.database_url)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    os.makedirs(settings.thumbnails_dir, exist_ok=True)
    os.makedirs(settings.faces_dir, exist_ok=True)
    logger.info("Photo AI Backend started.")
    yield
    db.close()


app = FastAPI(title="Synology NAS AI Photo Search", lifespan=lifespan)


def _resolve_safe_path(root: str, rel_path: str, must_exist: bool = True) -> str:
    root_abs = os.path.abspath(root)
    target_abs = os.path.abspath(os.path.join(root_abs, rel_path.lstrip("/\\")))
    if os.path.commonpath([root_abs, target_abs]) != root_abs:
        raise HTTPException(status_code=400, detail="Invalid file path.")
    if must_exist and not os.path.isfile(target_abs):
        raise HTTPException(status_code=404, detail="File not found.")
    return target_abs


def _save_b64_asset(root: str, rel_path: Optional[str], b64_data: Optional[str]) -> None:
    if not rel_path or not b64_data:
        return
    abs_path = _resolve_safe_path(root, rel_path, must_exist=False)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    raw = base64.b64decode(b64_data)
    with open(abs_path, "wb") as f:
        f.write(raw)


# ---------------------- Auth Endpoints ----------------------


class LoginRequest(BaseModel):
    password: str


@app.get("/api/auth/me")
def auth_me(request: Request):
    if not settings.app_password:
        return {"auth_enabled": False, "authenticated": True}
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    return {
        "auth_enabled": True,
        "authenticated": bool(token and verify_session_token(token)),
    }


@app.post("/api/auth/login")
def auth_login(req: LoginRequest, response: Response):
    if not verify_password(req.password):
        raise HTTPException(status_code=401, detail="비밀번호가 올바르지 않습니다.")
    token = create_session_token()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
    )
    return {"ok": True}


@app.post("/api/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"ok": True}


# ---------------------- Search Endpoints ----------------------


class SearchRequest(BaseModel):
    query: str = ""
    mode: Literal["hybrid", "semantic", "ocr", "filename"] = "hybrid"
    media_type: Optional[Literal["all", "image", "video"]] = "all"
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    folder: Optional[str] = None
    location: Optional[str] = None
    person_ids: list[int] = Field(default_factory=list)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=60, ge=1, le=200)


@app.post("/api/search", dependencies=[Depends(require_auth)])
async def search_media(req: SearchRequest):
    q = req.query.strip()
    mtype = None if req.media_type in (None, "all") else req.media_type

    if not q:
        return db.list_recent(
            media_type=mtype,
            date_from=req.date_from,
            date_to=req.date_to,
            folder=req.folder,
            location=req.location,
            person_ids=req.person_ids,
            page=req.page,
            page_size=req.page_size,
        )

    if req.mode == "filename":
        return db.list_recent(
            media_type=mtype,
            date_from=req.date_from,
            date_to=req.date_to,
            folder=req.folder,
            location=req.location,
            person_ids=req.person_ids,
            filename_query=q,
            page=req.page,
            page_size=req.page_size,
        )

    if req.mode == "ocr":
        return db.search_by_ocr(
            query_text=q,
            media_type=mtype,
            date_from=req.date_from,
            date_to=req.date_to,
            folder=req.folder,
            location=req.location,
            person_ids=req.person_ids,
            page=req.page,
            page_size=req.page_size,
        )

    try:
        emb_resp = await ml_client.embed_text(q)
    except Exception as exc:
        logger.exception("ML worker text embedding error: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="AI 워커가 아직 준비 중이거나 응답하지 않습니다. 잠시 후 다시 시도해 주세요.",
        ) from exc

    return db.search_by_vector(
        embedding=emb_resp["embedding"],
        query_text=q,
        hybrid_boost=(req.mode == "hybrid"),
        media_type=mtype,
        date_from=req.date_from,
        date_to=req.date_to,
        folder=req.folder,
        location=req.location,
        person_ids=req.person_ids,
        page=req.page,
        page_size=req.page_size,
    )


@app.post("/api/search/by-image", dependencies=[Depends(require_auth)])
async def search_by_image(
    file: UploadFile = File(...),
    media_type: Optional[str] = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=60, ge=1, le=200),
):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="이미지 파일이 비어 있습니다.")

    try:
        emb_resp = await ml_client.embed_image(
            filename=file.filename or "query.jpg",
            content=content,
            content_type=file.content_type or "image/jpeg",
        )
    except Exception as exc:
        logger.exception("ML worker image embedding error: %s", exc)
        raise HTTPException(
            status_code=503, detail="AI 워커 이미지 분석 중 오류가 발생했습니다."
        ) from exc

    mtype = None if media_type in (None, "all") else media_type
    return db.search_by_vector(
        embedding=emb_resp["embedding"],
        hybrid_boost=False,
        media_type=mtype,
        page=page,
        page_size=page_size,
    )


@app.get("/api/media/{media_id}/similar", dependencies=[Depends(require_auth)])
def search_similar_media(
    media_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=40, ge=1, le=200),
):
    emb = db.get_primary_embedding(media_id)
    if emb is None:
        raise HTTPException(status_code=404, detail="임베딩 정보를 찾을 수 없습니다.")
    return db.search_by_vector(
        embedding=emb,
        hybrid_boost=False,
        exclude_id=media_id,
        page=page,
        page_size=page_size,
    )


# ---------------------- People & Duplicates Endpoints ----------------------


@app.get("/api/people", dependencies=[Depends(require_auth)])
def list_people(include_hidden: bool = Query(default=False)):
    return {"items": db.list_people(include_hidden=include_hidden)}


class UpdatePersonRequest(BaseModel):
    name: Optional[str] = None
    is_hidden: Optional[bool] = None


@app.patch("/api/people/{person_id}", dependencies=[Depends(require_auth)])
def update_person(person_id: int, req: UpdatePersonRequest):
    updated = db.update_person(person_id, name=req.name, is_hidden=req.is_hidden)
    if not updated:
        raise HTTPException(status_code=404, detail="인물을 찾을 수 없습니다.")
    return updated


class MergePeopleRequest(BaseModel):
    target_id: int
    source_ids: list[int]


@app.post("/api/people/merge", dependencies=[Depends(require_auth)])
def merge_people(req: MergePeopleRequest):
    moved = db.merge_people(req.target_id, req.source_ids)
    return {"ok": True, "moved_faces": moved}


@app.post("/api/people/cluster", dependencies=[Depends(require_auth)])
async def cluster_people():
    try:
        return await ml_client.cluster_faces()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"얼굴 그룹화 실패: {exc}") from exc


@app.get("/api/faces/thumb/{thumb_path:path}", dependencies=[Depends(require_auth)])
def get_face_thumb(thumb_path: str):
    abs_path = _resolve_safe_path(settings.faces_dir, thumb_path)
    return FileResponse(
        abs_path,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/duplicates", dependencies=[Depends(require_auth)])
def get_duplicates(limit_groups: int = Query(default=100, ge=1, le=500)):
    return db.get_duplicates(limit_groups=limit_groups)


# ---------------------- Media Serving Endpoints ----------------------


@app.get("/api/media/{media_id}", dependencies=[Depends(require_auth)])
def get_media_detail(media_id: int):
    item = db.get_media_item(media_id)
    if not item:
        raise HTTPException(status_code=404, detail="미디어를 찾을 수 없습니다.")
    return item


@app.get("/api/media/{media_id}/thumbnail", dependencies=[Depends(require_auth)])
def get_media_thumbnail(media_id: int, thumb: Optional[str] = Query(default=None)):
    item = db.get_media_item(media_id)
    if not item:
        raise HTTPException(status_code=404, detail="미디어를 찾을 수 없습니다.")
    rel_thumb = thumb or item.get("thumb_path")
    if not rel_thumb:
        raise HTTPException(status_code=404, detail="썸네일이 없습니다.")
    abs_thumb = _resolve_safe_path(settings.thumbnails_dir, rel_thumb)
    return FileResponse(
        abs_thumb,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/media/{media_id}/preview", dependencies=[Depends(require_auth)])
def get_media_preview(media_id: int):
    item = db.get_media_item(media_id)
    if not item:
        raise HTTPException(status_code=404, detail="미디어를 찾을 수 없습니다.")
    abs_path = _resolve_safe_path(settings.photos_root, item["rel_path"])
    ext = os.path.splitext(abs_path)[1].lower()

    if ext in (".heic", ".heif"):
        with Image.open(abs_path) as raw_img:
            rgb = ImageOps.exif_transpose(raw_img).convert("RGB")
            rgb.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=88)
            buf.seek(0)
        return StreamingResponse(
            buf,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    mime, _ = mimetypes.guess_type(abs_path)
    return FileResponse(
        abs_path,
        media_type=mime or "application/octet-stream",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/api/media/{media_id}/stream", dependencies=[Depends(require_auth)])
def stream_media(media_id: int, request: Request, download: bool = Query(default=False)):
    item = db.get_media_item(media_id)
    if not item:
        raise HTTPException(status_code=404, detail="미디어를 찾을 수 없습니다.")
    abs_path = _resolve_safe_path(settings.photos_root, item["rel_path"])
    file_size = os.path.getsize(abs_path)
    mime, _ = mimetypes.guess_type(abs_path)
    content_type = mime or "application/octet-stream"

    if download:
        return FileResponse(
            abs_path,
            media_type=content_type,
            filename=item["file_name"],
        )

    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(
            abs_path,
            media_type=content_type,
            headers={"Accept-Ranges": "bytes"},
        )

    try:
        range_spec = range_header.strip().lower().replace("bytes=", "")
        start_s, end_s = range_spec.split("-", 1)
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else file_size - 1
        end = min(end, file_size - 1)
        if start > end or start < 0:
            raise ValueError("Invalid range")
    except ValueError as exc:
        raise HTTPException(status_code=416, detail="Invalid Range header") from exc

    chunk_len = end - start + 1

    def file_iterator(path: str, offset: int, length: int, block_size: int = 1024 * 512):
        with open(path, "rb") as f:
            f.seek(offset)
            remaining = length
            while remaining > 0:
                data = f.read(min(block_size, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(chunk_len),
    }
    return StreamingResponse(
        file_iterator(abs_path, start, chunk_len),
        status_code=206,
        media_type=content_type,
        headers=headers,
    )


# ---------------------- Indexer & PC Worker Ingest Endpoints ----------------------


@app.get("/api/indexer/status", dependencies=[Depends(require_auth)])
async def indexer_status():
    stats = db.get_stats()
    try:
        worker_status = await ml_client.get_status()
    except Exception as exc:
        worker_status = {"error": str(exc), "is_scanning": False}
    return {"db": stats, "worker": worker_status}


@app.post("/api/indexer/scan", dependencies=[Depends(require_auth)])
async def trigger_scan():
    try:
        return await ml_client.trigger_scan(force=True)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"AI 워커 연결 실패: {exc}") from exc


@app.get("/api/indexer/existing", dependencies=[Depends(require_ingest_key)])
def get_existing_manifest():
    return {"items": db.get_existing_manifest()}


@app.post("/api/indexer/cluster-faces", dependencies=[Depends(require_ingest_key)])
async def ingest_cluster_faces():
    try:
        return await ml_client.cluster_faces()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"얼굴 그룹화 실패: {exc}") from exc


class FaceIngestItem(BaseModel):
    bbox: list[float]
    det_score: Optional[float] = None
    face_thumb: Optional[str] = None
    face_thumb_b64: Optional[str] = None
    embedding: list[float]


class FrameIngestItem(BaseModel):
    frame_index: int = 0
    timestamp_sec: float = 0.0
    frame_thumb: Optional[str] = None
    frame_thumb_b64: Optional[str] = None
    embedding: list[float]
    ocr_text: Optional[str] = None
    ocr_blocks: list[dict[str, Any]] = Field(default_factory=list)
    faces: list[FaceIngestItem] = Field(default_factory=list)


class MediaIngestItem(BaseModel):
    rel_path: str
    file_name: str
    folder_path: str = ""
    media_type: Literal["image", "video"]
    file_size: int
    mtime_epoch: int
    sha256: Optional[str] = None
    phash: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    duration_sec: Optional[float] = None
    taken_at: Optional[str] = None
    gps_lat: Optional[float] = None
    gps_lon: Optional[float] = None
    location_text: Optional[str] = None
    camera_model: Optional[str] = None
    thumb_path: Optional[str] = None
    model_version: str
    frames: list[FrameIngestItem]


class BatchIngestRequest(BaseModel):
    items: list[MediaIngestItem]


@app.post("/api/indexer/ingest", dependencies=[Depends(require_ingest_key)])
def ingest_batch(req: BatchIngestRequest):
    ids: list[int] = []
    for item in req.items:
        # Save WebP thumbnails & face crops sent by PC bulk indexer into /data
        for fr in item.frames:
            _save_b64_asset(settings.thumbnails_dir, fr.frame_thumb, fr.frame_thumb_b64)
            for fc in fr.faces:
                _save_b64_asset(settings.faces_dir, fc.face_thumb, fc.face_thumb_b64)
        ids.append(db.ingest_media_item(item.model_dump()))
    return {"ingested": len(ids), "ids": ids}


# ---------------------- Health & Frontend SPA ----------------------


@app.get("/api/health")
def health():
    return {"ok": True}


if os.path.isdir(settings.static_dir):
    assets_dir = os.path.join(settings.static_dir, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found.")
        candidate = os.path.join(settings.static_dir, full_path)
        if full_path and os.path.isfile(candidate):
            return FileResponse(candidate)
        return FileResponse(os.path.join(settings.static_dir, "index.html"))
