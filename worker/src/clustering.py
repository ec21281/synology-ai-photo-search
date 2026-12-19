import logging
import random

import numpy as np

from .db import WorkerDB

logger = logging.getLogger(__name__)

# ArcFace L2-normalized cosine thresholds
EXISTING_PERSON_MIN_SIM = 0.52
EDGE_MIN_SIM = 0.56
TOP_K_NEIGHBORS = 30
CHUNK_SIZE = 512
CW_ITERATIONS = 20
MIN_CLUSTER_SIZE = 2


def _chinese_whispers_cluster(
    mat: np.ndarray,
    edge_min_sim: float = EDGE_MIN_SIM,
    top_k: int = TOP_K_NEIGHBORS,
    iterations: int = CW_ITERATIONS,
) -> list[tuple[int, list[int]]]:
    """
    Memory-bounded face clustering via chunked Top-K cosine graph + Chinese Whispers.
    Uses < 300MB RAM even for 50,000+ faces (unlike N x N DBSCAN which OOMs on NAS).
    Returns list of (representative_index, member_indices) for clusters of size >= MIN_CLUSTER_SIZE.
    """
    n = mat.shape[0]
    if n < MIN_CLUSTER_SIZE:
        return []

    # Build bounded symmetric Top-K adjacency lists in small row chunks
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

    # Run Chinese Whispers iterations on nodes that have at least 1 neighbor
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
        if len(members) < MIN_CLUSTER_SIZE:
            continue
        # Pick the most central face (highest sum of edge weights) as cover thumbnail
        rep = max(members, key=lambda u: sum(adj[u].values()))
        results.append((rep, members))

    results.sort(key=lambda item: len(item[1]), reverse=True)
    return results


def cluster_unassigned_faces(db: WorkerDB) -> dict[str, int]:
    """
    1) Assigns new unassigned faces to existing people if cosine similarity >= 0.52.
    2) Runs low-memory chunked Chinese Whispers on remaining faces to discover new people.
    """
    unassigned = db.get_unassigned_faces()
    if not unassigned:
        return {"matched_existing": 0, "new_people": 0, "clustered_faces": 0}

    logger.info("Starting memory-safe face clustering for %d unassigned faces...", len(unassigned))

    centroids = db.get_people_centroids()
    matched_existing = 0
    remaining: list[tuple[int, np.ndarray]] = []

    if centroids:
        person_ids = [c[0] for c in centroids]
        centroid_mat = np.vstack([c[1] for c in centroids]).astype(np.float32)
        norms = np.linalg.norm(centroid_mat, axis=1, keepdims=True)
        centroid_mat = centroid_mat / np.clip(norms, 1e-12, None)

        assignments: list[tuple[int, int]] = []
        for face_id, vec in unassigned:
            v = np.asarray(vec, dtype=np.float32)
            v = v / max(float(np.linalg.norm(v)), 1e-12)
            sims = centroid_mat @ v
            best_idx = int(np.argmax(sims))
            if float(sims[best_idx]) >= EXISTING_PERSON_MIN_SIM:
                assignments.append((face_id, person_ids[best_idx]))
            else:
                remaining.append((face_id, v))

        if assignments:
            db.assign_faces_to_people(assignments)
            matched_existing = len(assignments)
    else:
        for face_id, vec in unassigned:
            v = np.asarray(vec, dtype=np.float32)
            v = v / max(float(np.linalg.norm(v)), 1e-12)
            remaining.append((face_id, v))

    new_people = 0
    clustered_faces = 0

    if len(remaining) >= MIN_CLUSTER_SIZE:
        mat = np.vstack([r[1] for r in remaining]).astype(np.float32)
        clusters = _chinese_whispers_cluster(mat)
        all_assignments: list[tuple[int, int]] = []

        for rep_idx, member_indices in clusters:
            cover_face_id = remaining[rep_idx][0]
            person_id = db.create_person(cover_face_id=cover_face_id)
            for idx in member_indices:
                all_assignments.append((remaining[idx][0], person_id))
            new_people += 1
            clustered_faces += len(member_indices)

        if all_assignments:
            db.assign_faces_to_people(all_assignments)

    logger.info(
        "Face clustering complete: matched_existing=%d, new_people=%d, clustered_faces=%d",
        matched_existing,
        new_people,
        clustered_faces,
    )
    return {
        "matched_existing": matched_existing,
        "new_people": new_people,
        "clustered_faces": clustered_faces,
    }
