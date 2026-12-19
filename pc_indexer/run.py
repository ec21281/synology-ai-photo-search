"""
Phase 4 - High-Speed PC Bulk Indexer for Synology NAS AI Photo Search

Runs the EXACT same ONNX AI pipeline (SigLIP 2 + RapidOCR Korean + InsightFace + Offline GPS)
on a fast Windows/macOS/Linux PC against an SMB-mounted NAS photo share,
and streams embeddings + OCR + faces + WebP thumbnails to the NAS API in batches.
"""

import argparse
import base64
import logging
import os
import sys
import time
from typing import Any

import httpx
from tqdm import tqdm

# Reuse worker/src directly so preprocessing & ONNX models are 100% identical to NAS
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WORKER_ROOT = os.path.join(REPO_ROOT, "worker")
if WORKER_ROOT not in sys.path:
    sys.path.insert(0, WORKER_ROOT)

from src.config import (  # noqa: E402
    IGNORED_DIR_NAMES,
    IGNORED_FILE_PREFIXES,
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    WorkerSettings,
)
from src.embedder import Siglip2Embedder  # noqa: E402
from src.face_engine import FaceEngine  # noqa: E402
from src.media_processor import process_image_file, process_video_file  # noqa: E402
from src.ocr_engine import KoreanOcrEngine  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("pc_indexer")


def discover_files(root: str) -> list[tuple[str, str, str]]:
    results: list[tuple[str, str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root):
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


def flush_batch(client: httpx.Client, nas_url: str, headers: dict[str, str], batch: list[dict[str, Any]]) -> None:
    if not batch:
        return
    for attempt in range(3):
        try:
            resp = client.post(
                f"{nas_url}/api/indexer/ingest",
                headers=headers,
                json={"items": batch},
                timeout=120.0,
            )
            resp.raise_for_status()
            return
        except Exception as exc:
            if attempt == 2:
                raise
            logger.warning("Batch upload failed (attempt %d/3): %s — retrying...", attempt + 1, exc)
            time.sleep(2.0 * (attempt + 1))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Synology NAS AI Photo Search - High-Speed PC Bulk Indexer"
    )
    parser.add_argument(
        "--photos-root",
        required=True,
        help="로컬 PC에 마운트된 NAS 사진 폴더 경로 (예: Z:\\ 또는 \\\\192.168.0.10\\photo)",
    )
    parser.add_argument(
        "--nas-url",
        required=True,
        help="시놀로지 NAS 웹앱 주소 (예: http://192.168.0.10:8765)",
    )
    parser.add_argument(
        "--api-key",
        required=True,
        help="NAS .env에 설정한 INGEST_API_KEY",
    )
    parser.add_argument(
        "--device",
        default="auto",
        choices=["auto", "cpu", "cuda", "dml"],
        help="추론 장치 (auto: GPU 자동 감지 후 CPU 폴백)",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=max(2, (os.cpu_count() or 4) - 2),
        help="ONNX Runtime CPU 스레드 수",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=6,
        help="NAS로 한 번에 전송할 배치 크기",
    )
    parser.add_argument(
        "--precision",
        default="int8",
        choices=["int8", "fp16", "fp32"],
        help="SigLIP 2 정밀도 (NAS .env의 SIGLIP_PRECISION과 반드시 동일하게 유지!)",
    )
    parser.add_argument(
        "--no-ocr",
        action="store_true",
        help="OCR 텍스트 추출 비활성화",
    )
    parser.add_argument(
        "--no-faces",
        action="store_true",
        help="얼굴 감지/인식 비활성화",
    )
    parser.add_argument(
        "--cache-dir",
        default=os.path.join(os.path.dirname(__file__), ".cache"),
        help="PC에 ONNX 모델을 캐시할 로컬 폴더",
    )
    args = parser.parse_args()

    nas_url = args.nas_url.rstrip("/")
    headers = {"X-API-Key": args.api_key}

    if not os.path.isdir(args.photos_root):
        logger.error("사진 폴더를 찾을 수 없습니다: %s", args.photos_root)
        sys.exit(1)

    pc_settings = WorkerSettings(
        database_url="",
        photos_root=args.photos_root,
        data_dir=args.cache_dir,
        model_repo="onnx-community/siglip2-base-patch16-256-ONNX",
        model_precision=args.precision,
        face_model_pack="buffalo_s",
        enable_ocr=not args.no_ocr,
        enable_faces=not args.no_faces,
        omp_num_threads=args.threads,
        idle_unload_seconds=0,
        scan_interval_seconds=600,
        index_schedule_window="",
        video_keyframe_interval_sec=4.0,
        video_max_keyframes=45,
        device=args.device,
    )

    logger.info("NAS 서버 연결 확인 중: %s", nas_url)
    with httpx.Client(timeout=60.0) as client:
        existing_resp = client.get(f"{nas_url}/api/indexer/existing", headers=headers)
        existing_resp.raise_for_status()
        existing_map: dict[str, list[Any]] = existing_resp.json().get("items", {})
        logger.info("NAS 기존 인덱싱 항목 %d건 로드 완료 (이어하기 자동 적용).", len(existing_map))

        discovered = discover_files(args.photos_root)
        logger.info("총 %d개 미디어 파일 발견 (모델 버전: %s)", len(discovered), pc_settings.model_version)

        embedder = Siglip2Embedder(pc_settings)
        ocr_engine = KoreanOcrEngine(pc_settings)
        face_engine = FaceEngine(pc_settings)

        batch: list[dict[str, Any]] = []
        indexed = 0
        skipped = 0
        failed = 0

        pbar = tqdm(discovered, desc="PC 고속 분석", unit="file")
        for abs_path, rel_path, mtype in pbar:
            try:
                stat = os.stat(abs_path)
                file_size = stat.st_size
                mtime_epoch = int(stat.st_mtime)
            except OSError:
                failed += 1
                continue

            prev = existing_map.get(rel_path)
            if (
                prev is not None
                and abs(prev[0] - mtime_epoch) <= 2
                and prev[1] == file_size
                and prev[2] == "done"
                and prev[3] == pc_settings.model_version
            ):
                skipped += 1
                pbar.set_postfix(ok=indexed, skip=skipped, err=failed)
                continue

            try:
                if mtype == "image":
                    processed = process_image_file(
                        abs_path=abs_path,
                        rel_path=rel_path,
                        thumbs_root=None,
                        file_size=file_size,
                        mtime_epoch=mtime_epoch,
                    )
                else:
                    processed = process_video_file(
                        abs_path=abs_path,
                        rel_path=rel_path,
                        thumbs_root=None,
                        file_size=file_size,
                        mtime_epoch=mtime_epoch,
                        interval_sec=pc_settings.video_keyframe_interval_sec,
                        max_keyframes=pc_settings.video_max_keyframes,
                    )

                frames_payload: list[dict[str, Any]] = []
                for fr in processed.frames:
                    emb = embedder.encode_image(fr.image)
                    run_extra = mtype == "image" or (fr.frame_index % 2 == 0)
                    ocr_text = ""
                    ocr_blocks: list[dict[str, Any]] = []
                    faces_payload: list[dict[str, Any]] = []

                    if run_extra:
                        ocr_text, ocr_blocks = ocr_engine.extract_text(fr.image)
                        detected_faces = face_engine.detect_faces(
                            fr.image,
                            media_key=f"{rel_path}:{fr.frame_index}",
                            save_to_disk=False,
                        )
                        for fc in detected_faces:
                            faces_payload.append(
                                {
                                    "bbox": fc.bbox,
                                    "det_score": fc.det_score,
                                    "face_thumb": fc.face_thumb_rel,
                                    "face_thumb_b64": base64.b64encode(
                                        fc.face_thumb_webp_bytes
                                    ).decode("ascii"),
                                    "embedding": fc.embedding,
                                }
                            )

                    frames_payload.append(
                        {
                            "frame_index": fr.frame_index,
                            "timestamp_sec": fr.timestamp_sec,
                            "frame_thumb": fr.thumb_rel_path,
                            "frame_thumb_b64": base64.b64encode(
                                fr.thumb_webp_bytes
                            ).decode("ascii"),
                            "embedding": emb,
                            "ocr_text": ocr_text or None,
                            "ocr_blocks": ocr_blocks,
                            "faces": faces_payload,
                        }
                    )

                batch.append(
                    {
                        "rel_path": processed.rel_path,
                        "file_name": processed.file_name,
                        "folder_path": processed.folder_path,
                        "media_type": processed.media_type,
                        "file_size": processed.file_size,
                        "mtime_epoch": processed.mtime_epoch,
                        "sha256": processed.sha256,
                        "phash": processed.phash,
                        "width": processed.width,
                        "height": processed.height,
                        "duration_sec": processed.duration_sec,
                        "taken_at": processed.taken_at.isoformat()
                        if processed.taken_at
                        else None,
                        "gps_lat": processed.gps_lat,
                        "gps_lon": processed.gps_lon,
                        "location_text": processed.location_text,
                        "camera_model": processed.camera_model,
                        "thumb_path": processed.thumb_path,
                        "model_version": pc_settings.model_version,
                        "frames": frames_payload,
                    }
                )

                if len(batch) >= args.batch_size:
                    flush_batch(client, nas_url, headers, batch)
                    indexed += len(batch)
                    batch.clear()
            except KeyboardInterrupt:
                logger.info("사용자 중단 감지 — 남은 배치 저장 중...")
                flush_batch(client, nas_url, headers, batch)
                indexed += len(batch)
                batch.clear()
                break
            except Exception as exc:
                failed += 1
                logger.warning("실패 (%s): %s", rel_path, exc)

            pbar.set_postfix(ok=indexed, skip=skipped, err=failed)

        if batch:
            flush_batch(client, nas_url, headers, batch)
            indexed += len(batch)
            batch.clear()

        logger.info("PC 인덱싱 완료: 신규/업데이트=%d, 건너뜀=%d, 실패=%d", indexed, skipped, failed)

        if indexed > 0 and not args.no_faces:
            logger.info("NAS에서 인물(얼굴) 자동 그룹화 실행 요청 중...")
            try:
                c_resp = client.post(
                    f"{nas_url}/api/indexer/cluster-faces",
                    headers=headers,
                    timeout=300.0,
                )
                c_resp.raise_for_status()
                logger.info("얼굴 그룹화 완료: %s", c_resp.json())
            except Exception as exc:
                logger.warning("얼굴 그룹화 자동 실행 실패 (웹 UI에서 수동 실행 가능): %s", exc)


if __name__ == "__main__":
    main()
