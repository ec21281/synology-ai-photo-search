-- ============================================================
-- Synology NAS AI Photo Search - PostgreSQL 16 Schema
-- Extensions: pgvector (semantic/face search), pg_trgm (Korean OCR/filename search)
-- ============================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 1. 원본 미디어 파일 메타데이터 (원본 폴더 기준 상대 경로를 고유 키로 사용)
CREATE TABLE IF NOT EXISTS media_items (
    id              BIGSERIAL PRIMARY KEY,
    rel_path        TEXT UNIQUE NOT NULL,
    file_name       TEXT NOT NULL,
    folder_path     TEXT NOT NULL DEFAULT '',
    media_type      VARCHAR(10) NOT NULL CHECK (media_type IN ('image', 'video')),
    file_size       BIGINT NOT NULL,
    mtime_epoch     BIGINT NOT NULL,
    sha256          CHAR(64),
    phash           VARCHAR(32),
    width           INT,
    height          INT,
    duration_sec    REAL,
    taken_at        TIMESTAMPTZ,
    gps_lat         DOUBLE PRECISION,
    gps_lon         DOUBLE PRECISION,
    location_text   TEXT,
    camera_model    TEXT,
    thumb_path      TEXT,
    index_status    VARCHAR(20) NOT NULL DEFAULT 'pending',
    error_message   TEXT,
    model_version   VARCHAR(128),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_media_items_status ON media_items (index_status);
CREATE INDEX IF NOT EXISTS idx_media_items_taken_at ON media_items (taken_at DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS idx_media_items_media_type ON media_items (media_type);
CREATE INDEX IF NOT EXISTS idx_media_items_sha256 ON media_items (sha256) WHERE sha256 IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_media_items_file_name_trgm ON media_items USING gin (file_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_media_items_folder_trgm ON media_items USING gin (folder_path gin_trgm_ops);

-- 2. 프레임별 시각 임베딩 (이미지 = 1행, 동영상 = 키프레임 수만큼 N행)
-- SigLIP 2 Base (patch16-256) 출력 차원 = 768
CREATE TABLE IF NOT EXISTS media_frames (
    id              BIGSERIAL PRIMARY KEY,
    media_id        BIGINT NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
    frame_index     INT NOT NULL DEFAULT 0,
    timestamp_sec   REAL NOT NULL DEFAULT 0,
    frame_thumb     TEXT,
    embedding       vector(768) NOT NULL,
    UNIQUE (media_id, frame_index)
);

CREATE INDEX IF NOT EXISTS idx_media_frames_media_id ON media_frames (media_id);
CREATE INDEX IF NOT EXISTS idx_media_frames_embedding ON media_frames
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- 3. OCR 추출 텍스트 (Phase 2 확장 대비 사전 생성)
CREATE TABLE IF NOT EXISTS ocr_texts (
    id              BIGSERIAL PRIMARY KEY,
    media_id        BIGINT NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
    frame_id        BIGINT REFERENCES media_frames(id) ON DELETE CASCADE,
    full_text       TEXT NOT NULL,
    blocks_json     JSONB
);

CREATE INDEX IF NOT EXISTS idx_ocr_texts_media_id ON ocr_texts (media_id);
CREATE INDEX IF NOT EXISTS idx_ocr_texts_trgm ON ocr_texts USING gin (full_text gin_trgm_ops);

-- 4. 인물 그룹 & 감지된 얼굴 (Phase 3 확장 대비 사전 생성)
CREATE TABLE IF NOT EXISTS people (
    id              BIGSERIAL PRIMARY KEY,
    name            TEXT,
    cover_face_id   BIGINT,
    is_hidden       BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS faces (
    id              BIGSERIAL PRIMARY KEY,
    media_id        BIGINT NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
    frame_id        BIGINT REFERENCES media_frames(id) ON DELETE CASCADE,
    person_id       BIGINT REFERENCES people(id) ON DELETE SET NULL,
    bbox_json       JSONB NOT NULL,
    det_score       REAL,
    face_thumb      TEXT,
    embedding       vector(512)
);

CREATE INDEX IF NOT EXISTS idx_faces_media_id ON faces (media_id);
CREATE INDEX IF NOT EXISTS idx_faces_person_id ON faces (person_id);
CREATE INDEX IF NOT EXISTS idx_faces_embedding ON faces
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- 5. 인덱싱 작업 이력 및 상태 추적
CREATE TABLE IF NOT EXISTS index_jobs (
    id              BIGSERIAL PRIMARY KEY,
    worker_type     VARCHAR(20) NOT NULL DEFAULT 'nas', -- 'nas' | 'pc'
    status          VARCHAR(20) NOT NULL DEFAULT 'running', -- running | completed | failed
    scanned_files   INT NOT NULL DEFAULT 0,
    indexed_files   INT NOT NULL DEFAULT 0,
    skipped_files   INT NOT NULL DEFAULT 0,
    failed_files    INT NOT NULL DEFAULT 0,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at     TIMESTAMPTZ,
    message         TEXT
);
