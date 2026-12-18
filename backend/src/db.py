from datetime import datetime
from typing import Any, Optional

from pgvector import Vector
from pgvector.psycopg import register_vector
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def _configure_conn(conn: psycopg.Connection) -> None:
    register_vector(conn)


class AppDB:
    def __init__(self, database_url: str) -> None:
        self.pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=8,
            configure=_configure_conn,
            open=True,
        )

    def close(self) -> None:
        self.pool.close()

    @staticmethod
    def _build_filters(
        media_type: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        folder: Optional[str] = None,
        exclude_id: Optional[int] = None,
    ) -> tuple[list[str], list[Any]]:
        clauses = ["m.index_status = 'done'"]
        params: list[Any] = []

        if media_type in ("image", "video"):
            clauses.append("m.media_type = %s")
            params.append(media_type)
        if date_from:
            clauses.append("m.taken_at >= %s::timestamptz")
            params.append(date_from)
        if date_to:
            clauses.append("m.taken_at < (%s::date + INTERVAL '1 day')")
            params.append(date_to)
        if folder:
            clauses.append("m.folder_path ILIKE %s")
            params.append(f"%{folder.strip()}%")
        if exclude_id is not None:
            clauses.append("m.id != %s")
            params.append(exclude_id)

        return clauses, params

    def list_recent(
        self,
        media_type: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        folder: Optional[str] = None,
        filename_query: Optional[str] = None,
        page: int = 1,
        page_size: int = 60,
    ) -> dict[str, Any]:
        clauses, params = self._build_filters(
            media_type=media_type,
            date_from=date_from,
            date_to=date_to,
            folder=folder,
        )
        if filename_query:
            like = f"%{filename_query.strip()}%"
            clauses.append(
                "(m.file_name ILIKE %s OR m.folder_path ILIKE %s OR COALESCE(m.location_text, '') ILIKE %s)"
            )
            params.extend([like, like, like])

        where_sql = " AND ".join(clauses)
        offset = (page - 1) * page_size

        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(f"SELECT COUNT(*) AS cnt FROM media_items m WHERE {where_sql}", params)
                total = cur.fetchone()["cnt"]

                cur.execute(
                    f"""
                    SELECT
                        m.id, m.rel_path, m.file_name, m.folder_path, m.media_type,
                        m.width, m.height, m.duration_sec, m.taken_at,
                        m.location_text, m.camera_model, m.thumb_path,
                        0.0 AS matched_timestamp_sec,
                        NULL::real AS score
                    FROM media_items m
                    WHERE {where_sql}
                    ORDER BY m.taken_at DESC NULLS LAST, m.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    [*params, page_size, offset],
                )
                items = cur.fetchall()

        return {"total": total, "page": page, "page_size": page_size, "items": items}

    def search_by_vector(
        self,
        embedding: list[float],
        query_text: Optional[str] = None,
        hybrid_boost: bool = True,
        media_type: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        folder: Optional[str] = None,
        exclude_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 60,
    ) -> dict[str, Any]:
        clauses, filter_params = self._build_filters(
            media_type=media_type,
            date_from=date_from,
            date_to=date_to,
            folder=folder,
            exclude_id=exclude_id,
        )
        where_sql = " AND ".join(clauses)
        offset = (page - 1) * page_size
        vec = Vector(embedding)

        boost_sql = "0.0"
        boost_params: list[Any] = []
        if hybrid_boost and query_text:
            like = f"%{query_text.strip()}%"
            boost_sql = (
                "CASE WHEN (m.file_name ILIKE %s OR m.folder_path ILIKE %s "
                "OR COALESCE(m.location_text, '') ILIKE %s) THEN 0.20 ELSE 0.0 END"
            )
            boost_params = [like, like, like]

        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    f"""
                    SELECT COUNT(DISTINCT f.media_id) AS cnt
                    FROM media_frames f
                    JOIN media_items m ON m.id = f.media_id
                    WHERE {where_sql}
                    """,
                    filter_params,
                )
                total = cur.fetchone()["cnt"]

                cur.execute(
                    f"""
                    WITH best_frames AS (
                        SELECT DISTINCT ON (f.media_id)
                            f.media_id,
                            f.timestamp_sec,
                            f.frame_thumb,
                            (1.0 - (f.embedding <=> %s)) AS semantic_score
                        FROM media_frames f
                        JOIN media_items m ON m.id = f.media_id
                        WHERE {where_sql}
                        ORDER BY f.media_id, (f.embedding <=> %s) ASC
                    )
                    SELECT
                        m.id, m.rel_path, m.file_name, m.folder_path, m.media_type,
                        m.width, m.height, m.duration_sec, m.taken_at,
                        m.location_text, m.camera_model,
                        COALESCE(bf.frame_thumb, m.thumb_path) AS thumb_path,
                        bf.timestamp_sec AS matched_timestamp_sec,
                        ROUND((bf.semantic_score + ({boost_sql}))::numeric, 4)::real AS score
                    FROM best_frames bf
                    JOIN media_items m ON m.id = bf.media_id
                    ORDER BY (bf.semantic_score + ({boost_sql})) DESC, m.taken_at DESC NULLS LAST
                    LIMIT %s OFFSET %s
                    """,
                    [
                        vec,
                        *filter_params,
                        vec,
                        *boost_params,
                        *boost_params,
                        page_size,
                        offset,
                    ],
                )
                items = cur.fetchall()

        return {"total": total, "page": page, "page_size": page_size, "items": items}

    def get_media_item(self, media_id: int) -> Optional[dict[str, Any]]:
        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT
                        id, rel_path, file_name, folder_path, media_type,
                        file_size, mtime_epoch, sha256, phash,
                        width, height, duration_sec, taken_at,
                        gps_lat, gps_lon, location_text, camera_model,
                        thumb_path, index_status, model_version, created_at, updated_at
                    FROM media_items
                    WHERE id = %s AND index_status != 'deleted'
                    """,
                    (media_id,),
                )
                item = cur.fetchone()
                if not item:
                    return None

                cur.execute(
                    """
                    SELECT id, frame_index, timestamp_sec, frame_thumb
                    FROM media_frames
                    WHERE media_id = %s
                    ORDER BY frame_index ASC
                    """,
                    (media_id,),
                )
                item["frames"] = cur.fetchall()

                cur.execute(
                    """
                    SELECT full_text
                    FROM ocr_texts
                    WHERE media_id = %s
                    """,
                    (media_id,),
                )
                ocr_rows = cur.fetchall()
                item["ocr_text"] = "\n".join(r["full_text"] for r in ocr_rows if r["full_text"])
                return item

    def get_primary_embedding(self, media_id: int) -> Optional[list[float]]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT embedding
                    FROM media_frames
                    WHERE media_id = %s
                    ORDER BY frame_index ASC
                    LIMIT 1
                    """,
                    (media_id,),
                )
                row = cur.fetchone()
                if not row or row[0] is None:
                    return None
                return [float(x) for x in row[0]]

    def get_stats(self) -> dict[str, Any]:
        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE index_status = 'done' AND media_type = 'image') AS indexed_images,
                        COUNT(*) FILTER (WHERE index_status = 'done' AND media_type = 'video') AS indexed_videos,
                        COUNT(*) FILTER (WHERE index_status = 'error') AS error_files,
                        COUNT(*) FILTER (WHERE index_status = 'pending') AS pending_files
                    FROM media_items
                    """
                )
                counts = cur.fetchone()

                cur.execute(
                    """
                    SELECT id, worker_type, status, scanned_files, indexed_files,
                           skipped_files, failed_files, started_at, finished_at, message
                    FROM index_jobs
                    ORDER BY id DESC
                    LIMIT 5
                    """
                )
                recent_jobs = cur.fetchall()

        return {**counts, "recent_jobs": recent_jobs}

    def ingest_media_item(self, payload: dict[str, Any]) -> int:
        """Upserts a media item and its frame embeddings sent by an external PC bulk indexer."""
        taken_at = payload.get("taken_at")
        if isinstance(taken_at, str) and taken_at:
            taken_at = datetime.fromisoformat(taken_at.replace("Z", "+00:00"))

        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO media_items (
                        rel_path, file_name, folder_path, media_type,
                        file_size, mtime_epoch, sha256, phash,
                        width, height, duration_sec, taken_at,
                        gps_lat, gps_lon, location_text, camera_model,
                        thumb_path, index_status, error_message, model_version, updated_at
                    )
                    VALUES (
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, 'done', NULL, %s, NOW()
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
                        payload["rel_path"],
                        payload["file_name"],
                        payload.get("folder_path", ""),
                        payload["media_type"],
                        payload["file_size"],
                        payload["mtime_epoch"],
                        payload.get("sha256"),
                        payload.get("phash"),
                        payload.get("width"),
                        payload.get("height"),
                        payload.get("duration_sec"),
                        taken_at,
                        payload.get("gps_lat"),
                        payload.get("gps_lon"),
                        payload.get("location_text"),
                        payload.get("camera_model"),
                        payload.get("thumb_path"),
                        payload.get("model_version"),
                    ),
                )
                media_id = cur.fetchone()[0]

                cur.execute("DELETE FROM media_frames WHERE media_id = %s", (media_id,))
                for fr in payload.get("frames", []):
                    cur.execute(
                        """
                        INSERT INTO media_frames (media_id, frame_index, timestamp_sec, frame_thumb, embedding)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (
                            media_id,
                            fr.get("frame_index", 0),
                            fr.get("timestamp_sec", 0.0),
                            fr.get("frame_thumb"),
                            Vector(fr["embedding"]),
                        ),
                    )
            conn.commit()
            return media_id
