import logging
import random
import threading

import numpy as np

from .db import WorkerDB

logger = logging.getLogger(__name__)

# ArcFace L2-normalized cosine thresholds
EXISTING_PERSON_MIN_SIM = 0.52
EDGE_MIN_SIM = 0.57
TOP_K_NEIGHBORS = 30
CHUNK_SIZE = 512
CW_ITERATIONS = 20
# Require a person to appear across at least 3 distinct photos/videos
# so random passersby in a single video clip don't flood the People tab.
MIN_DISTINCT_MEDIA = 3

_cluster_lock = threading.Lock()


def _chinese_whispers_cluster(
    mat: np.ndarray,
    media_ids: list[int],
    edge_min_sim: float = EDGE_MIN_SIM,
    top_k: int = TOP_K_NEIGHBORS,
    iterations: int = CW_ITERATIONS,
) -> list[tuple[int, list[int]]]:
    """
    Memory-bounded face clustering via chunked Top-K cosine graph + Chinese Whispers.
    Uses < 300MB RAM even for 50,000+ faces.
    Returns list of (representative_index, member_indices) for clusters appearing in
    at least MIN_DISTINCT_MEDIA separate photos/videos.
    """
    n = mat.shape[0]
    if n < MIN_DISTINCT_MEDIA:
        return []

    adj: list[dict[int, float]] = [{} for _ in range(n)]
    k_limit = min(top_k + 1, n)

    for start in range(0, n, CHUNK_SIZE):
        end = min(start + CHUNK_SIZE, n)
        sims = mat[start:end] @ mat.T  # shape: (chunk, n), float32

        if n > k_limit:
            top_idx = np.argpartition(sims, -k_limit, axis=1)[:, -k_limit:]
        else:
            top_idx = np.broadcast_to(np.arange(n), (end - start, n))

        for r in range(end - start):
            u = start + r
            row_sims = sims[r]
            for c in top_idx[r].tolist():
                if c == u:
                    continue
                w = float(row_sims[c])
                if w >= edge_min_sim:
                    if c not in adj[u] or w > adj[u][c]:
                        adj[u][c] = w
                    if u not in adj[c] or w > adj[c][u]:
                        adj[c][u] = w

    labels = list(range(n))
    active_nodes = [i for i in range(n) if adj[i]]
    rng = random.Random(42)

    for _ in range(iterations):
        rng.shuffle(active_nodes)
        changed = 0
        for u in active_nodes:
            weight_by_label: dict[int, float] = {}
            for v, w in adj[u].items():
                lbl = labels[v]
                weight_by_label[lbl] = weight_by_label.get(lbl, 0.0) + w
            best_label = max(weight_by_label.items(), key=lambda kv: kv[1])[0]
            if best_label != labels[u]:
                labels[u] = best_label
                changed += 1
        if changed == 0:
            break

    groups: dict[int, list[int]] = {}
    for u in active_nodes:
        groups.setdefault(labels[u], []).append(u)

    results: list[tuple[int, list[int]]] = []
    for members in groups.values():
        distinct_media = {media_ids[u] for u in members}
        if len(distinct_media) < MIN_DISTINCT_MEDIA:
            continue
        rep = max(members, key=lambda u: sum(adj[u].values()))
        results.append((rep, members))

    results.sort(key=lambda item: len({media_ids[u] for u in item[1]}), reverse=True)
    return results


def cluster_unassigned_faces(db: WorkerDB) -> dict[str, int]:
    """
    1) Removes any orphan/empty unnamed people rows from previous interrupted runs.
    2) Assigns unassigned faces to existing people if cosine similarity >= 0.52.
    3) Runs low-memory chunked Chinese Whispers on remaining faces and commits in 1 transaction.
    """
    if not _cluster_lock.acquire(blocking=False):
        logger.info("Face clustering already running; skipping duplicate request.")
        return {"matched_existing": 0, "new_people": 0, "clustered_faces": 0, "already_running": 1}

    try:
        cleaned = db.cleanup_empty_people()
        if cleaned:
            logger.info("Cleaned up %d empty/orphan unnamed people rows.", cleaned)

        unassigned = db.get_unassigned_faces()
        if not unassigned:
            return {"matched_existing": 0, "new_people": 0, "clustered_faces": 0, "cleaned_orphans": cleaned}

        logger.info("Starting fast face clustering for %d unassigned faces...", len(unassigned))

        centroids = db.get_people_centroids()
        matched_existing = 0
        remaining: list[tuple[int, int, np.ndarray]] = []  # (face_id, media_id, norm_vec)

        if centroids:
            person_ids = [c[0] for c in centroids]
            centroid_mat = np.vstack([c[1] for c in centroids]).astype(np.float32)
            norms = np.linalg.norm(centroid_mat, axis=1, keepdims=True)
            centroid_mat = centroid_mat / np.clip(norms, 1e-12, None)

            assignments: list[tuple[int, int]] = []
            for face_id, media_id, vec in unassigned:
                v = np.asarray(vec, dtype=np.float32)
                v = v / max(float(np.linalg.norm(v)), 1e-12)
                sims = centroid_mat @ v
                best_idx = int(np.argmax(sims))
                if float(sims[best_idx]) >= EXISTING_PERSON_MIN_SIM:
                    assignments.append((face_id, person_ids[best_idx]))
                else:
                    remaining.append((face_id, media_id, v))

            if assignments:
                db.assign_faces_to_people(assignments)
                matched_existing = len(assignments)
        else:
            for face_id, media_id, vec in unassigned:
                v = np.asarray(vec, dtype=np.float32)
                v = v / max(float(np.linalg.norm(v)), 1e-12)
                remaining.append((face_id, media_id, v))

        new_people = 0
        clustered_faces = 0

        if len(remaining) >= MIN_DISTINCT_MEDIA:
            mat = np.vstack([r[2] for r in remaining]).astype(np.float32)
            media_ids = [r[1] for r in remaining]
            raw_clusters = _chinese_whispers_cluster(mat, media_ids)

            db_clusters: list[tuple[int, list[int]]] = [
                (remaining[rep_idx][0], [remaining[idx][0] for idx in member_indices])
                for rep_idx, member_indices in raw_clusters
            ]
            new_people, clustered_faces = db.create_people_and_assign_batch(db_clusters)

        logger.info(
            "Face clustering complete: cleaned=%d, matched_existing=%d, new_people=%d, clustered_faces=%d",
            cleaned,
            matched_existing,
            new_people,
            clustered_faces,
        )
        return {
            "cleaned_orphans": cleaned,
            "matched_existing": matched_existing,
            "new_people": new_people,
            "clustered_faces": clustered_faces,
        }
    finally:
        _cluster_lock.release()
