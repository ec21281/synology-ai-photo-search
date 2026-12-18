import logging

import numpy as np
from sklearn.cluster import DBSCAN

from .db import WorkerDB

logger = logging.getLogger(__name__)

# ArcFace L2-normalized cosine thresholds
EXISTING_PERSON_MIN_SIM = 0.52
DBSCAN_COSINE_EPS = 0.42
DBSCAN_MIN_SAMPLES = 2


def cluster_unassigned_faces(db: WorkerDB) -> dict[str, int]:
    """
    1) Assigns new unassigned faces to existing people if cosine similarity >= 0.52.
    2) Runs cosine DBSCAN on remaining unassigned faces to discover new people clusters.
    """
    unassigned = db.get_unassigned_faces()
    if not unassigned:
        return {"matched_existing": 0, "new_people": 0, "clustered_faces": 0}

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

    if len(remaining) >= DBSCAN_MIN_SAMPLES:
        mat = np.vstack([r[1] for r in remaining])
        clustering = DBSCAN(
            eps=DBSCAN_COSINE_EPS,
            min_samples=DBSCAN_MIN_SAMPLES,
            metric="cosine",
            n_jobs=1,
        ).fit(mat)

        groups: dict[int, list[int]] = {}
        for idx, label in enumerate(clustering.labels_):
            if label == -1:
                continue
            groups.setdefault(int(label), []).append(remaining[idx][0])

        for face_ids in groups.values():
            person_id = db.create_person(cover_face_id=face_ids[0])
            db.assign_faces_to_people([(fid, person_id) for fid in face_ids])
            new_people += 1
            clustered_faces += len(face_ids)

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
