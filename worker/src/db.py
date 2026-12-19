import json
import logging
from typing import Any, Optional

import numpy as np
from pgvector import Vector
from pgvector.psycopg import register_vector
import psycopg
from psycopg_pool import ConnectionPool

from .face_engine import DetectedFace
from .media_processor import ProcessedMedia

logger = logging.getLogger(__name__)


def _configure_conn(conn: psycopg.Connection) -> None:
    register_vector(conn)


def _vec_to_numpy(val: Any) -> np.ndarray:
    if hasattr(val, "to_numpy"):
        return np.asarray(val.to_numpy(), dtype=np.float32)
    if hasattr(val, "to_list"):
        return np.asarray(val.to_list(), dtype=np.float32)
    return np.asarray(val, dtype=np.float32)


class WorkerDB:
    def __init__(self, database_url: str) -> None:
        self.pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=4,
            configure=_configure_conn,
            open=True,
        )

    def close(self) -> None:
        self.pool.close()

    def get_existing_media_map(
        self,
    ) -> dict[str, tuple[int, int, int, str, Optional[str]]]:
        """Returns {rel_path: (id, mtime_epoch, file_size, index_status, model_version)}."""
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT rel_path, id, mtime_epoch, file_size, index_status, model_version
                    FROM media_items
                    """
                )
                return {
                    row[0]: (row[1], row[2], row[3], row[4], row[5])
                    for row in cur.fetchall()
                }

    def upsert_media_full(
        self,
        media: ProcessedMedia,
        frame_records: list[
            tuple[
                int,  # frame_index
                float,  # timestamp_sec
                str,  # frame_thumb
                list[float],  # siglip embedding
                str,  # ocr full_text
                list[dict[str, Any]],  # ocr blocks
                list[DetectedFace],  # faces in this frame
            ]
        ],
        model_version: str,
    ) -> int:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO media_items (
                        rel_path, file_name, folder_path, media_type,
                        file_size, mtime_epoch, sha256, phash,
                        width, height, duration_sec, taken_at,
                        gps_lat, gps_lon, location_text, camera_model, thumb_path,
                        index_status, error_message, model_version, updated_at
                    )
                    VALUES (
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        'done', NULL, %s, NOW()
                    )
                    ON CONFLICT (rel_path) DO UPDATE SET
                        file_name = EXCLUDED.file_name,
                        folder_path = EXCLUDED.folder_path,
                        media_type = EXCLUDED.media_type,
                        file_size = EXCLUDED.file_size,
                        mtime_epoch = EXCLUDED.mtime_epoch,
                        sha256 = EXCLUDED.sha256,
                        phash = EXCLUDED.phash,
                        width = EXCLUDED.width,
                        height = EXCLUDED.height,
                        duration_sec = EXCLUDED.duration_sec,
                        taken_at = EXCLUDED.taken_at,
                        gps_lat = EXCLUDED.gps_lat,
                        gps_lon = EXCLUDED.gps_lon,
                        location_text = EXCLUDED.location_text,
                        camera_model = EXCLUDED.camera_model,
                        thumb_path = EXCLUDED.thumb_path,
                        index_status = 'done',
                        error_message = NULL,
                        model_version = EXCLUDED.model_version,
                        updated_at = NOW()
                    RETURNING id
                    """,
                    (
                        media.rel_path,
                        media.file_name,
                        media.folder_path,
                        media.media_type,
                        media.file_size,
                        media.mtime_epoch,
                        media.sha256,
                        media.phash,
                        media.width,
                        media.height,
                        media.duration_sec,
                        media.taken_at,
                        media.gps_lat,
                        media.gps_lon,
                        media.location_text,
                        media.camera_model,
                        media.thumb_path,
                        model_version,
                    ),
                )
                media_id = cur.fetchone()[0]

                # CASCADE deletes dependent ocr_texts and faces linked to media_frames
                cur.execute("DELETE FROM media_frames WHERE media_id = %s", (media_id,))
                cur.execute("DELETE FROM ocr_texts WHERE media_id = %s", (media_id,))
                cur.execute("DELETE FROM faces WHERE media_id = %s", (media_id,))

                for frame_idx, ts_sec, frame_thumb, emb, ocr_text, ocr_blocks, faces in frame_records:
                    cur.execute(
                        """
                        INSERT INTO media_frames (media_id, frame_index, timestamp_sec, frame_thumb, embedding)
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (media_id, frame_idx, ts_sec, frame_thumb, Vector(emb)),
                    )
                    frame_id = cur.fetchone()[0]

                    if ocr_text:
                        cur.execute(
                            """
                            INSERT INTO ocr_texts (media_id, frame_id, full_text, blocks_json)
                            VALUES (%s, %s, %s, %s::jsonb)
                            """,
                            (media_id, frame_id, ocr_text, json.dumps(ocr_blocks, ensure_ascii=False)),
                        )

                    for face in faces:
                        cur.execute(
                            """
                            INSERT INTO faces (media_id, frame_id, bbox_json, det_score, face_thumb, embedding)
                            VALUES (%s, %s, %s::jsonb, %s, %s, %s)
                            """,
                            (
                                media_id,
                                frame_id,
                                json.dumps(face.bbox),
                                face.det_score,
                                face.face_thumb_rel,
                                Vector(face.embedding),
                            ),
                        )
            conn.commit()
            return media_id

    def get_unassigned_faces(self) -> list[tuple[int, int, np.ndarray]]:
        """Returns list of (face_id, media_id, embedding)."""
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT f.id, f.media_id, f.embedding
                    FROM faces f
                    JOIN media_items m ON m.id = f.media_id
                    WHERE f.person_id IS NULL
                      AND f.embedding IS NOT NULL
                      AND m.index_status = 'done'
                    ORDER BY f.id ASC
                    """
                )
                return [
                    (row[0], row[1], _vec_to_numpy(row[2])) for row in cur.fetchall()
                ]

    def get_people_centroids(self) -> list[tuple[int, np.ndarray]]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT f.person_id, AVG(f.embedding)
                    FROM faces f
                    JOIN people p ON p.id = f.person_id
                    WHERE f.person_id IS NOT NULL
                      AND f.embedding IS NOT NULL
                      AND p.is_hidden = FALSE
                    GROUP BY f.person_id
                    """
                )
                return [(row[0], _vec_to_numpy(row[1])) for row in cur.fetchall()]

    def cleanup_empty_people(self) -> int:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM people p
                    WHERE p.name IS NULL
                      AND NOT EXISTS (
                          SELECT 1 FROM faces f WHERE f.person_id = p.id
                      )
                    """
                )
                deleted = cur.rowcount
            conn.commit()
            return deleted

    def create_people_and_assign_batch(
        self, clusters: list[tuple[int, list[int]]]
    ) -> tuple[int, int]:
        """Creates people rows and assigns all face_ids in a SINGLE fast transaction."""
        if not clusters:
            return 0, 0
        all_assignments: list[tuple[int, int]] = []
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                for cover_face_id, face_ids in clusters:
                    cur.execute(
                        "INSERT INTO people (cover_face_id) VALUES (%s) RETURNING id",
                        (cover_face_id,),
                    )
                    person_id = cur.fetchone()[0]
                    for fid in face_ids:
                        all_assignments.append((person_id, fid))

                cur.executemany(
                    "UPDATE faces SET person_id = %s WHERE id = %s",
                    all_assignments,
                )
            conn.commit()
        return len(clusters), len(all_assignments)

    def assign_faces_to_people(self, assignments: list[tuple[int, int]]) -> None:
        if not assignments:
            return
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    "UPDATE faces SET person_id = %s WHERE id = %s",
                    [(person_id, face_id) for face_id, person_id in assignments],
                )
            conn.commit()

    def mark_media_error(
        self,
        rel_path: str,
        file_name: str,
        folder_path: str,
        media_type: str,
        file_size: int,
        mtime_epoch: int,
        error_msg: str,
    ) -> None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO media_items (
                        rel_path, file_name, folder_path, media_type,
                        file_size, mtime_epoch, index_status, error_message, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'error', %s, NOW())
                    ON CONFLICT (rel_path) DO UPDATE SET
                        file_size = EXCLUDED.file_size,
                        mtime_epoch = EXCLUDED.mtime_epoch,
                        index_status = 'error',
                        error_message = EXCLUDED.error_message,
                        updated_at = NOW()
                    """,
                    (
                        rel_path,
                        file_name,
                        folder_path,
                        media_type,
                        file_size,
                        mtime_epoch,
                        error_msg[:500],
                    ),
                )
            conn.commit()

    def mark_missing_deleted(self, missing_paths: list[str]) -> int:
        if not missing_paths:
            return 0
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE media_items
                    SET index_status = 'deleted', updated_at = NOW()
                    WHERE rel_path = ANY(%s) AND index_status != 'deleted'
                    """,
                    (missing_paths,),
                )
                count = cur.rowcount
            conn.commit()
            return count

    def create_job(self, worker_type: str = "nas") -> int:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO index_jobs (worker_type, status)
                    VALUES (%s, 'running')
                    RETURNING id
                    """,
                    (worker_type,),
                )
                job_id = cur.fetchone()[0]
            conn.commit()
            return job_id

    def finish_job(
        self,
        job_id: int,
        status: str,
        scanned: int,
        indexed: int,
        skipped: int,
        failed: int,
        message: Optional[str] = None,
    ) -> None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE index_jobs
                    SET status = %s,
                        scanned_files = %s,
                        indexed_files = %s,
                        skipped_files = %s,
                        failed_files = %s,
                        finished_at = NOW(),
                        message = %s
                    WHERE id = %s
                    """,
                    (status, scanned, indexed, skipped, failed, message, job_id),
                )
            conn.commit()
