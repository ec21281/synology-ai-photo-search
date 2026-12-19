from datetime import datetime
import json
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
        location: Optional[str] = None,
        person_ids: Optional[list[int]] = None,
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
        if location:
            clauses.append("COALESCE(m.location_text, '') ILIKE %s")
            params.append(f"%{location.strip()}%")
        if person_ids:
            for pid in person_ids:
                clauses.append(
                    "EXISTS (SELECT 1 FROM faces pf WHERE pf.media_id = m.id AND pf.person_id = %s)"
                )
                params.append(pid)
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
        location: Optional[str] = None,
        person_ids: Optional[list[int]] = None,
        filename_query: Optional[str] = None,
        page: int = 1,
        page_size: int = 60,
    ) -> dict[str, Any]:
        clauses, params = self._build_filters(
            media_type=media_type,
            date_from=date_from,
            date_to=date_to,
            folder=folder,
            location=location,
            person_ids=person_ids,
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
                cur.execute(
                    f"SELECT COUNT(*) AS cnt FROM media_items m WHERE {where_sql}",
                    params,
                )
                total = cur.fetchone()["cnt"]

                cur.execute(
                    f"""
                    SELECT
                        m.id, m.rel_path, m.file_name, m.folder_path, m.media_type,
                        m.width, m.height, m.duration_sec, m.taken_at,
                        m.location_text, m.camera_model, m.thumb_path,
                        0.0 AS matched_timestamp_sec,
                        NULL::real AS score,
                        NULL::text AS ocr_snippet
                    FROM media_items m
                    WHERE {where_sql}
                    ORDER BY m.taken_at DESC NULLS LAST, m.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    [*params, page_size, offset],
                )
                items = cur.fetchall()

        return {"total": total, "page": page, "page_size": page_size, "items": items}

    def search_by_ocr(
        self,
        query_text: str,
        media_type: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        folder: Optional[str] = None,
        location: Optional[str] = None,
        person_ids: Optional[list[int]] = None,
        page: int = 1,
        page_size: int = 60,
    ) -> dict[str, Any]:
        clauses, filter_params = self._build_filters(
            media_type=media_type,
            date_from=date_from,
            date_to=date_to,
            folder=folder,
            location=location,
            person_ids=person_ids,
        )
        like = f"%{query_text.strip()}%"
        clauses.append("o.full_text ILIKE %s")
        where_sql = " AND ".join(clauses)
        offset = (page - 1) * page_size

        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    f"""
                    SELECT COUNT(DISTINCT m.id) AS cnt
                    FROM ocr_texts o
                    JOIN media_items m ON m.id = o.media_id
                    WHERE {where_sql}
                    """,
                    [*filter_params, like],
                )
                total = cur.fetchone()["cnt"]

                cur.execute(
                    f"""
                    SELECT DISTINCT ON (m.id)
                        m.id, m.rel_path, m.file_name, m.folder_path, m.media_type,
                        m.width, m.height, m.duration_sec, m.taken_at,
                        m.location_text, m.camera_model,
                        COALESCE(mf.frame_thumb, m.thumb_path) AS thumb_path,
                        COALESCE(mf.timestamp_sec, 0.0) AS matched_timestamp_sec,
                        1.0::real AS score,
                        LEFT(o.full_text, 160) AS ocr_snippet
                    FROM ocr_texts o
                    JOIN media_items m ON m.id = o.media_id
                    LEFT JOIN media_frames mf ON mf.id = o.frame_id
                    WHERE {where_sql}
                    ORDER BY m.id, m.taken_at DESC NULLS LAST
                    LIMIT %s OFFSET %s
                    """,
                    [*filter_params, like, page_size, offset],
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
        location: Optional[str] = None,
        person_ids: Optional[list[int]] = None,
        exclude_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 60,
    ) -> dict[str, Any]:
        clauses, filter_params = self._build_filters(
            media_type=media_type,
            date_from=date_from,
            date_to=date_to,
            folder=folder,
            location=location,
            person_ids=person_ids,
            exclude_id=exclude_id,
        )
        where_sql = " AND ".join(clauses)
        offset = (page - 1) * page_size
        vec = Vector(embedding)

        meta_boost_sql = "0.0"
        ocr_boost_sql = "0.0"
        ocr_snippet_sql = "NULL::text"
        boost_params: list[Any] = []
        snippet_params: list[Any] = []

        if hybrid_boost and query_text:
            like = f"%{query_text.strip()}%"
            meta_boost_sql = (
                "CASE WHEN (m.file_name ILIKE %s OR m.folder_path ILIKE %s "
                "OR COALESCE(m.location_text, '') ILIKE %s) THEN 0.22 ELSE 0.0 END"
            )
            ocr_boost_sql = (
                "CASE WHEN EXISTS (SELECT 1 FROM ocr_texts o "
                "WHERE o.media_id = m.id AND o.full_text ILIKE %s) THEN 0.35 ELSE 0.0 END"
            )
            ocr_snippet_sql = (
                "(SELECT LEFT(o.full_text, 140) FROM ocr_texts o "
                "WHERE o.media_id = m.id AND o.full_text ILIKE %s LIMIT 1)"
            )
            boost_params = [like, like, like, like]
            snippet_params = [like]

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
                        ROUND((bf.semantic_score + ({meta_boost_sql}) + ({ocr_boost_sql}))::numeric, 4)::real AS score,
                        {ocr_snippet_sql} AS ocr_snippet
                    FROM best_frames bf
                    JOIN media_items m ON m.id = bf.media_id
                    ORDER BY (bf.semantic_score + ({meta_boost_sql}) + ({ocr_boost_sql})) DESC,
                             m.taken_at DESC NULLS LAST
                    LIMIT %s OFFSET %s
                    """,
                    [
                        vec,
                        *filter_params,
                        vec,
                        *boost_params,
                        *snippet_params,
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
                    "SELECT full_text FROM ocr_texts WHERE media_id = %s ORDER BY id ASC",
                    (media_id,),
                )
                ocr_rows = cur.fetchall()
                item["ocr_text"] = "\n".join(
                    r["full_text"] for r in ocr_rows if r["full_text"]
                )

                cur.execute(
                    """
                    SELECT f.id AS face_id, f.person_id, f.face_thumb,
                           p.name AS person_name
                    FROM faces f
                    LEFT JOIN people p ON p.id = f.person_id
                    WHERE f.media_id = %s
                    ORDER BY f.det_score DESC NULLS LAST
                    """,
                    (media_id,),
                )
                item["faces"] = cur.fetchall()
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
                val = row[0]
                if hasattr(val, "to_list"):
                    return [float(x) for x in val.to_list()]
                if hasattr(val, "to_numpy"):
                    return [float(x) for x in val.to_numpy().tolist()]
                return [float(x) for x in val]

    # ---------------------- People / Faces ----------------------

    def list_people(self, include_hidden: bool = False, limit: int = 200) -> list[dict[str, Any]]:
        hidden_clause = "" if include_hidden else "WHERE p.is_hidden = FALSE"
        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    f"""
                    SELECT
                        p.id,
                        p.name,
                        p.is_hidden,
                        COUNT(DISTINCT f.media_id) AS photo_count,
                        COALESCE(cf.face_thumb, MIN(f.face_thumb)) AS cover_face_thumb
                    FROM people p
                    JOIN faces f ON f.person_id = p.id
                    JOIN media_items m ON m.id = f.media_id AND m.index_status = 'done'
                    LEFT JOIN faces cf ON cf.id = p.cover_face_id
                    {hidden_clause}
                    GROUP BY p.id, p.name, p.is_hidden, cf.face_thumb
                    ORDER BY (p.name IS NOT NULL) DESC, COUNT(DISTINCT f.media_id) DESC, p.id ASC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return cur.fetchall()

    def update_person(
        self, person_id: int, name: Optional[str] = None, is_hidden: Optional[bool] = None
    ) -> Optional[dict[str, Any]]:
        updates: list[str] = []
        params: list[Any] = []
        if name is not None:
            cleaned = name.strip() or None
            updates.append("name = %s")
            params.append(cleaned)
        if is_hidden is not None:
            updates.append("is_hidden = %s")
            params.append(is_hidden)
        if not updates:
            return None

        params.append(person_id)
        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    f"""
                    UPDATE people
                    SET {', '.join(updates)}
                    WHERE id = %s
                    RETURNING id, name, is_hidden
                    """,
                    params,
                )
                row = cur.fetchone()
            conn.commit()
            return row

    def merge_people(self, target_id: int, source_ids: list[int]) -> int:
        clean_sources = [sid for sid in set(source_ids) if sid != target_id]
        if not clean_sources:
            return 0
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE faces SET person_id = %s WHERE person_id = ANY(%s)",
                    (target_id, clean_sources),
                )
                moved = cur.rowcount
                cur.execute("DELETE FROM people WHERE id = ANY(%s)", (clean_sources,))
            conn.commit()
            return moved

    # ---------------------- Duplicates ----------------------

    def get_duplicates(self, limit_groups: int = 100) -> dict[str, Any]:
        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                # 1. Exact duplicates (identical SHA-256)
                cur.execute(
                    """
                    WITH dup_hashes AS (
                        SELECT sha256, COUNT(*) AS cnt, SUM(file_size) - MIN(file_size) AS wasted_bytes
                        FROM media_items
                        WHERE index_status = 'done' AND sha256 IS NOT NULL
                        GROUP BY sha256
                        HAVING COUNT(*) > 1
                        ORDER BY wasted_bytes DESC
                        LIMIT %s
                    )
                    SELECT
                        d.sha256, d.wasted_bytes,
                        m.id, m.rel_path, m.file_name, m.folder_path, m.media_type,
                        m.file_size, m.width, m.height, m.taken_at, m.thumb_path
                    FROM dup_hashes d
                    JOIN media_items m ON m.sha256 = d.sha256 AND m.index_status = 'done'
                    ORDER BY d.wasted_bytes DESC, d.sha256, m.rel_path ASC
                    """,
                    (limit_groups,),
                )
                exact_rows = cur.fetchall()

                exact_map: dict[str, dict[str, Any]] = {}
                exact_media_ids: set[int] = set()
                for r in exact_rows:
                    key = r["sha256"]
                    exact_media_ids.add(r["id"])
                    if key not in exact_map:
                        exact_map[key] = {
                            "group_key": key[:12],
                            "kind": "exact",
                            "wasted_bytes": r["wasted_bytes"],
                            "items": [],
                        }
                    exact_map[key]["items"].append(
                        {
                            "id": r["id"],
                            "rel_path": r["rel_path"],
                            "file_name": r["file_name"],
                            "folder_path": r["folder_path"],
                            "media_type": r["media_type"],
                            "file_size": r["file_size"],
                            "width": r["width"],
                            "height": r["height"],
                            "taken_at": r["taken_at"],
                            "thumb_path": r["thumb_path"],
                        }
                    )

                # 2. Visually near-identical duplicates (same pHash, different SHA-256)
                cur.execute(
                    """
                    WITH dup_phash AS (
                        SELECT phash
                        FROM media_items
                        WHERE index_status = 'done' AND phash IS NOT NULL
                        GROUP BY phash
                        HAVING COUNT(DISTINCT COALESCE(sha256, id::text)) > 1
                        LIMIT %s
                    )
                    SELECT
                        d.phash,
                        m.id, m.rel_path, m.file_name, m.folder_path, m.media_type,
                        m.file_size, m.width, m.height, m.taken_at, m.thumb_path
                    FROM dup_phash d
                    JOIN media_items m ON m.phash = d.phash AND m.index_status = 'done'
                    ORDER BY d.phash, m.file_size DESC
                    """,
                    (limit_groups,),
                )
                sim_rows = cur.fetchall()

                sim_map: dict[str, dict[str, Any]] = {}
                for r in sim_rows:
                    key = r["phash"]
                    if key not in sim_map:
                        sim_map[key] = {
                            "group_key": key,
                            "kind": "similar",
                            "wasted_bytes": 0,
                            "items": [],
                        }
                    sim_map[key]["items"].append(
                        {
                            "id": r["id"],
                            "rel_path": r["rel_path"],
                            "file_name": r["file_name"],
                            "folder_path": r["folder_path"],
                            "media_type": r["media_type"],
                            "file_size": r["file_size"],
                            "width": r["width"],
                            "height": r["height"],
                            "taken_at": r["taken_at"],
                            "thumb_path": r["thumb_path"],
                        }
                    )

        return {
            "exact_groups": list(exact_map.values()),
            "similar_groups": list(sim_map.values()),
        }

    # ---------------------- Stats & PC Worker Ingest ----------------------

    def get_stats(self) -> dict[str, Any]:
        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE index_status = 'done' AND media_type = 'image') AS indexed_images,
                        COUNT(*) FILTER (WHERE index_status = 'done' AND media_type = 'video') AS indexed_videos,
                        COUNT(*) FILTER (WHERE index_status = 'error') AS error_files,
                        COUNT(*) FILTER (WHERE index_status = 'pending') AS pending_files,
                        (SELECT COUNT(*) FROM ocr_texts) AS ocr_entries,
                        (
                            SELECT COUNT(DISTINCT p.id)
                            FROM people p
                            JOIN faces f ON f.person_id = p.id
                            WHERE p.is_hidden = FALSE
                        ) AS people_count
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

    def get_existing_manifest(self) -> dict[str, list[Any]]:
        """Returns {rel_path: [mtime_epoch, file_size, index_status, model_version]} for PC indexer resume."""
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT rel_path, mtime_epoch, file_size, index_status, model_version
                    FROM media_items
                    WHERE index_status != 'deleted'
                    """
                )
                return {
                    row[0]: [row[1], row[2], row[3], row[4]] for row in cur.fetchall()
                }

    def ingest_media_item(self, payload: dict[str, Any]) -> int:
        """Upserts full media item (embeddings + OCR + faces) sent by PC bulk indexer."""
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
                cur.execute("DELETE FROM ocr_texts WHERE media_id = %s", (media_id,))
                cur.execute("DELETE FROM faces WHERE media_id = %s", (media_id,))

                for fr in payload.get("frames", []):
                    cur.execute(
                        """
                        INSERT INTO media_frames (media_id, frame_index, timestamp_sec, frame_thumb, embedding)
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            media_id,
                            fr.get("frame_index", 0),
                            fr.get("timestamp_sec", 0.0),
                            fr.get("frame_thumb"),
                            Vector(fr["embedding"]),
                        ),
                    )
                    frame_id = cur.fetchone()[0]

                    ocr_text = (fr.get("ocr_text") or "").strip()
                    if ocr_text:
                        cur.execute(
                            """
                            INSERT INTO ocr_texts (media_id, frame_id, full_text, blocks_json)
                            VALUES (%s, %s, %s, %s::jsonb)
                            """,
                            (
                                media_id,
                                frame_id,
                                ocr_text,
                                json.dumps(fr.get("ocr_blocks") or [], ensure_ascii=False),
                            ),
                        )

                    for fc in fr.get("faces") or []:
                        cur.execute(
                            """
                            INSERT INTO faces (media_id, frame_id, bbox_json, det_score, face_thumb, embedding)
                            VALUES (%s, %s, %s::jsonb, %s, %s, %s)
                            """,
                            (
                                media_id,
                                frame_id,
                                json.dumps(fc["bbox"]),
                                fc.get("det_score"),
                                fc.get("face_thumb"),
                                Vector(fc["embedding"]),
                            ),
                        )
            conn.commit()
            return media_id
