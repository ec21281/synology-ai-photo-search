from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
import logging
import os
import subprocess
import tempfile
from typing import Optional

import imagehash
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from .geo import reverse_geocode_offline

register_heif_opener()

logger = logging.getLogger(__name__)


@dataclass
class ProcessedFrame:
    frame_index: int
    timestamp_sec: float
    image: Image.Image
    thumb_rel_path: str
    thumb_webp_bytes: bytes


@dataclass
class ProcessedMedia:
    rel_path: str
    file_name: str
    folder_path: str
    media_type: str
    file_size: int
    mtime_epoch: int
    sha256: str
    phash: Optional[str]
    width: Optional[int]
    height: Optional[int]
    duration_sec: Optional[float]
    taken_at: Optional[datetime]
    gps_lat: Optional[float]
    gps_lon: Optional[float]
    location_text: Optional[str]
    camera_model: Optional[str]
    thumb_path: str
    frames: list[ProcessedFrame]


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _dms_to_decimal(dms, ref: str) -> Optional[float]:
    try:
        degrees = float(dms[0])
        minutes = float(dms[1])
        seconds = float(dms[2])
        decimal = degrees + (minutes / 60.0) + (seconds / 3600.0)
        if str(ref).upper() in ("S", "W"):
            decimal = -decimal
        return decimal
    except Exception:
        return None


def _parse_exif_datetime(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    cleaned = str(raw).strip().rstrip("\x00")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M:%S%z"):
        try:
            dt = datetime.strptime(cleaned, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue
    return None


def _extract_image_exif(
    img: Image.Image,
) -> tuple[Optional[datetime], Optional[float], Optional[float], Optional[str]]:
    taken_at: Optional[datetime] = None
    gps_lat: Optional[float] = None
    gps_lon: Optional[float] = None
    camera_model: Optional[str] = None

    try:
        exif = img.getexif()
        if not exif:
            return taken_at, gps_lat, gps_lon, camera_model

        make = str(exif.get(271, "")).strip().rstrip("\x00")
        model = str(exif.get(272, "")).strip().rstrip("\x00")
        if model:
            camera_model = (
                model
                if (not make or model.lower().startswith(make.lower()))
                else f"{make} {model}"
            )

        exif_ifd = exif.get_ifd(34665) or {}
        dt_str = exif_ifd.get(36867) or exif_ifd.get(36868) or exif.get(306)
        taken_at = _parse_exif_datetime(dt_str)

        gps_ifd = exif.get_ifd(34853) or {}
        if 1 in gps_ifd and 2 in gps_ifd and 3 in gps_ifd and 4 in gps_ifd:
            gps_lat = _dms_to_decimal(gps_ifd[2], gps_ifd[1])
            gps_lon = _dms_to_decimal(gps_ifd[4], gps_ifd[3])
    except Exception as exc:
        logger.debug("EXIF parse warning: %s", exc)

    return taken_at, gps_lat, gps_lon, camera_model


def _build_webp_thumbnail(
    img: Image.Image,
    thumbs_root: Optional[str],
    key: str,
    max_edge: int = 480,
) -> tuple[str, bytes]:
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()
    sub = digest[:2]
    rel_thumb = f"{sub}/{digest}.webp"

    thumb = img.convert("RGB")
    thumb.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    thumb.save(buf, format="WEBP", quality=82, method=4)
    webp_bytes = buf.getvalue()

    if thumbs_root:
        abs_thumb = os.path.join(thumbs_root, sub, f"{digest}.webp")
        os.makedirs(os.path.dirname(abs_thumb), exist_ok=True)
        with open(abs_thumb, "wb") as f:
            f.write(webp_bytes)

    return rel_thumb, webp_bytes


def process_image_file(
    abs_path: str,
    rel_path: str,
    thumbs_root: Optional[str],
    file_size: int,
    mtime_epoch: int,
) -> ProcessedMedia:
    sha256 = compute_sha256(abs_path)
    with Image.open(abs_path) as raw_img:
        taken_at, gps_lat, gps_lon, camera_model = _extract_image_exif(raw_img)
        img = ImageOps.exif_transpose(raw_img).convert("RGB")
        width, height = img.size
        phash = str(imagehash.phash(img))
        thumb_rel, thumb_bytes = _build_webp_thumbnail(img, thumbs_root, f"{rel_path}:0")
        frame_img = img.copy()

    if taken_at is None:
        taken_at = datetime.fromtimestamp(mtime_epoch, tz=timezone.utc)

    location_text = reverse_geocode_offline(gps_lat, gps_lon)

    return ProcessedMedia(
        rel_path=rel_path,
        file_name=os.path.basename(rel_path),
        folder_path=os.path.dirname(rel_path),
        media_type="image",
        file_size=file_size,
        mtime_epoch=mtime_epoch,
        sha256=sha256,
        phash=phash,
        width=width,
        height=height,
        duration_sec=None,
        taken_at=taken_at,
        gps_lat=gps_lat,
        gps_lon=gps_lon,
        location_text=location_text,
        camera_model=camera_model,
        thumb_path=thumb_rel,
        frames=[
            ProcessedFrame(
                frame_index=0,
                timestamp_sec=0.0,
                image=frame_img,
                thumb_rel_path=thumb_rel,
                thumb_webp_bytes=thumb_bytes,
            )
        ],
    )


def _probe_video(
    abs_path: str,
) -> tuple[Optional[int], Optional[int], float, Optional[datetime]]:
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        abs_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
    if proc.returncode != 0 or not proc.stdout:
        return None, None, 0.0, None

    data = json.loads(proc.stdout)
    width: Optional[int] = None
    height: Optional[int] = None
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "video":
            width = stream.get("width")
            height = stream.get("height")
            break

    fmt = data.get("format", {})
    duration = float(fmt.get("duration") or 0.0)
    creation_time = (fmt.get("tags") or {}).get("creation_time")
    taken_at: Optional[datetime] = None
    if creation_time:
        try:
            taken_at = datetime.fromisoformat(creation_time.replace("Z", "+00:00"))
        except ValueError:
            taken_at = None

    return width, height, duration, taken_at


def process_video_file(
    abs_path: str,
    rel_path: str,
    thumbs_root: Optional[str],
    file_size: int,
    mtime_epoch: int,
    interval_sec: float,
    max_keyframes: int,
) -> ProcessedMedia:
    sha256 = compute_sha256(abs_path)
    width, height, duration_sec, taken_at = _probe_video(abs_path)
    if taken_at is None:
        taken_at = datetime.fromtimestamp(mtime_epoch, tz=timezone.utc)

    effective_step = interval_sec
    if duration_sec > 0 and (duration_sec / effective_step) > max_keyframes:
        effective_step = duration_sec / float(max_keyframes)

    frames: list[ProcessedFrame] = []
    with tempfile.TemporaryDirectory(prefix="photoai_vid_") as tmpdir:
        out_pattern = os.path.join(tmpdir, "frame_%05d.jpg")
        if duration_sec > 0 and duration_sec >= effective_step:
            vf = f"fps=1/{effective_step:.4f},scale='min(640,iw)':-2"
            cmd = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                abs_path,
                "-vf",
                vf,
                "-frames:v",
                str(max_keyframes),
                "-q:v",
                "3",
                out_pattern,
            ]
        else:
            cmd = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                abs_path,
                "-vframes",
                "1",
                "-vf",
                "scale='min(640,iw)':-2",
                "-q:v",
                "3",
                os.path.join(tmpdir, "frame_00001.jpg"),
            ]

        subprocess.run(cmd, check=False, timeout=180)
        extracted = sorted(
            f for f in os.listdir(tmpdir) if f.startswith("frame_") and f.endswith(".jpg")
        )

        for idx, fname in enumerate(extracted):
            fpath = os.path.join(tmpdir, fname)
            with Image.open(fpath) as im:
                rgb = im.convert("RGB")
                ts = round(idx * effective_step, 2)
                frame_thumb, frame_bytes = _build_webp_thumbnail(
                    rgb, thumbs_root, f"{rel_path}:{idx}"
                )
                frames.append(
                    ProcessedFrame(
                        frame_index=idx,
                        timestamp_sec=ts,
                        image=rgb.copy(),
                        thumb_rel_path=frame_thumb,
                        thumb_webp_bytes=frame_bytes,
                    )
                )

    if not frames:
        raise RuntimeError(f"Could not extract any keyframes from video: {rel_path}")

    phash = str(imagehash.phash(frames[0].image))
    cover_thumb = frames[0].thumb_rel_path

    return ProcessedMedia(
        rel_path=rel_path,
        file_name=os.path.basename(rel_path),
        folder_path=os.path.dirname(rel_path),
        media_type="video",
        file_size=file_size,
        mtime_epoch=mtime_epoch,
        sha256=sha256,
        phash=phash,
        width=width,
        height=height,
        duration_sec=duration_sec,
        taken_at=taken_at,
        gps_lat=None,
        gps_lon=None,
        location_text=None,
        camera_model=None,
        thumb_path=cover_thumb,
        frames=frames,
    )
