from datetime import datetime
import logging
import os
import threading
from typing import Optional

from .config import (
    IGNORED_DIR_NAMES,
    IGNORED_FILE_PREFIXES,
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    WorkerSettings,
)
from .db import WorkerDB
from .embedder import Siglip2Embedder
from .media_processor import process_image_file, process_video_file

logger = logging.getLogger(__name__)


def _is_within_schedule_window(window: str) -> bool:
    """Checks if current local time falls inside 'HH:MM-HH:MM' (empty = always allowed)."""
    if not window:
        return True
    try:
        start_s, end_s = window.split("-", 1)
        sh, sm = map(int, start_s.strip().split(":"))
        eh, em = map(int, end_s.strip().split(":"))
        now = datetime.now()
        now_mins = now.hour * 60 + now.minute
        start_mins = sh * 60 + sm
        end_mins = eh * 60 + em
        if start_mins <= end_mins:
            return start_mins <= now_mins <= end_mins
        # Overnight window (e.g. 23:00-06:00)
        return now_mins >= start_mins or now_mins <= end_mins
    except Exception:
        logger.warning("Invalid INDEX_SCHEDULE_WINDOW='%s', defaulting to always allow.", window)
        return True


class MediaScanner:
    def __init__(
        self,
        settings: WorkerSettings,
        db: WorkerDB,
        embedder: Siglip2Embedder,
    ) -> None:
        self.settings = settings
        self.db = db
        self.embedder = embedder
        self._scan_lock = threading.Lock()

        self.is_scanning: bool = False
        self.current_file: Optional[str] = None
        self.total_candidates: int = 0
        self.processed_count: int = 0
        self.indexed_count: int = 0
        self.skipped_count: int = 0
        self.failed_count: int = 0
        self.last_scan_finished_at: Optional[str] = None
        self.last_error: Optional[str] = None

    def status_dict(self) -> dict:
        return {
            "is_scanning": self.is_scanning,
            "current_file": self.current_file,
            "total_candidates": self.total_candidates,
            "processed_count": self.processed_count,
            "indexed_count": self.indexed_count,
            "skipped_count": self.skipped_count,
            "failed_count": self.failed_count,
            "last_scan_finished_at": self.last_scan_finished_at,
            "last_error": self.last_error,
            "model_version": self.settings.model_version,
            "vision_model_loaded": self.embedder.is_vision_loaded,
            "text_model_loaded": self.embedder.is_text_loaded,
            "schedule_window": self.settings.index_schedule_window or "always",
        }

    def _discover_files(self) -> list[tuple[str, str, str]]:
        """Returns list of (abs_path, rel_path_posix, media_type)."""
        root = self.settings.photos_root
        if not os.path.isdir(root):
            logger.warning("PHOTOS_ROOT does not exist: %s", root)
            return []

        results: list[tuple[str, str, str]] = []
        for dirpath, dirnames, filenames in os.walk(root):
            # Prune Synology metadata and hidden folders in-place
            dirnames[:] = sorted(
                d for d in dirnames if d not in IGNORED_DIR_NAMES and not d.startswith(".")
            )
            for fname in sorted(filenames):
                if fname.startswith(IGNORED_FILE_PREFIXES):
                    continue
                ext = os.path.splitext(fname)[1].lower()
                if ext in IMAGE_EXTENSIONS:
                    mtype = "image"
                elif ext in VIDEO_EXTENSIONS:
                    mtype = "video"
                else:
                    continue

                abs_path = os.path.join(dirpath, fname)
                rel_path = os.path.relpath(abs_path, root).replace("\\", "/")
                results.append((abs_path, rel_path, mtype))
        return results

    def trigger_scan_async(self, force: bool = False) -> bool:
        if self.is_scanning:
            return False
        if not force and not _is_within_schedule_window(self.settings.index_schedule_window):
            logger.info(
                "Skipping scheduled scan outside INDEX_SCHEDULE_WINDOW (%s).",
                self.settings.index_schedule_window,
            )
            return False

        thread = threading.Thread(
            target=self.run_scan, kwargs={"force": force}, daemon=True
        )
        thread.start()
        return True

    def run_scan(self, force: bool = False) -> None:
        if not self._scan_lock.acquire(blocking=False):
            return

        job_id: Optional[int] = None
        try:
            self.is_scanning = True
            self.last_error = None
            self.current_file = None
            self.processed_count = 0
            self.indexed_count = 0
            self.skipped_count = 0
            self.failed_count = 0

            os.makedirs(self.settings.thumbnails_dir, exist_ok=True)
            job_id = self.db.create_job(worker_type="nas")

            discovered = self._discover_files()
            self.total_candidates = len(discovered)
            existing = self.db.get_existing_media_map()
            seen_paths: set[str] = set()

            logger.info("Scan started: %d media files discovered.", self.total_candidates)

            for abs_path, rel_path, mtype in discovered:
                seen_paths.add(rel_path)
                self.current_file = rel_path
                try:
                    stat = os.stat(abs_path)
                    file_size = stat.st_size
                    mtime_epoch = int(stat.st_mtime)
                except OSError as exc:
                    self.failed_count += 1
                    self.processed_count += 1
                    logger.warning("Cannot stat %s: %s", rel_path, exc)
                    continue

                prev = existing.get(rel_path)
                if (
                    prev is not None
                    and prev[1] == mtime_epoch
                    and prev[2] == file_size
                    and prev[3] == "done"
                    and prev[4] == self.settings.model_version
                ):
                    self.skipped_count += 1
                    self.processed_count += 1
                    continue

                try:
                    if mtype == "image":
                        processed = process_image_file(
                            abs_path=abs_path,
                            rel_path=rel_path,
                            thumbs_root=self.settings.thumbnails_dir,
                            file_size=file_size,
                            mtime_epoch=mtime_epoch,
                        )
                    else:
                        processed = process_video_file(
                            abs_path=abs_path,
                            rel_path=rel_path,
                            thumbs_root=self.settings.thumbnails_dir,
                            file_size=file_size,
                            mtime_epoch=mtime_epoch,
                            interval_sec=self.settings.video_keyframe_interval_sec,
                            max_keyframes=self.settings.video_max_keyframes,
                        )

                    frame_embeddings: list[tuple[int, float, str, list[float]]] = []
                    for fr in processed.frames:
                        emb = self.embedder.encode_image(fr.image)
                        frame_embeddings.append(
                            (fr.frame_index, fr.timestamp_sec, fr.thumb_rel_path, emb)
                        )

                    self.db.upsert_media_with_embeddings(
                        media=processed,
                        frame_embeddings=frame_embeddings,
                        model_version=self.settings.model_version,
                    )
                    self.indexed_count += 1
                except Exception as exc:
                    self.failed_count += 1
                    logger.exception("Failed to index %s: %s", rel_path, exc)
                    self.db.mark_media_error(
                        rel_path=rel_path,
                        file_name=os.path.basename(rel_path),
                        folder_path=os.path.dirname(rel_path),
                        media_type=mtype,
                        file_size=file_size,
                        mtime_epoch=mtime_epoch,
                        error_msg=str(exc),
                    )
                finally:
                    self.processed_count += 1

            # Mark removed files as deleted in DB (originals are never touched)
            missing = [
                p for p, info in existing.items() if p not in seen_paths and info[3] != "deleted"
            ]
            deleted_count = self.db.mark_missing_deleted(missing)
            if deleted_count:
                logger.info("Marked %d removed files as deleted in DB.", deleted_count)

            self.db.finish_job(
                job_id=job_id,
                status="completed",
                scanned=self.total_candidates,
                indexed=self.indexed_count,
                skipped=self.skipped_count,
                failed=self.failed_count,
                message=f"deleted={deleted_count}",
            )
            logger.info(
                "Scan finished: indexed=%d, skipped=%d, failed=%d",
                self.indexed_count,
                self.skipped_count,
                self.failed_count,
            )
        except Exception as exc:
            self.last_error = str(exc)
            logger.exception("Fatal scan error: %s", exc)
            if job_id is not None:
                self.db.finish_job(
                    job_id=job_id,
                    status="failed",
                    scanned=self.total_candidates,
                    indexed=self.indexed_count,
                    skipped=self.skipped_count,
                    failed=self.failed_count,
                    message=str(exc)[:500],
                )
        finally:
            self.current_file = None
            self.is_scanning = False
            self.last_scan_finished_at = datetime.now().isoformat(timespec="seconds")
            self._scan_lock.release()
