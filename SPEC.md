# 시놀로지 NAS AI 사진·동영상 검색 시스템 사양서 (SPEC)

> **문서 버전**: v1.0  
> **작성일**: 2026-12-18  
> **목표**: 시놀로지 NAS(x86_64 `+` 시리즈, RAM 8GB+)에 저장된 1만~5만 장 규모의 사진·동영상을 **외부 클라우드 전송 없이 100% 로컬 AI**로 검색하는 커스텀 Docker 웹 애플리케이션 구축

---

## 1. 프로젝트 개요 및 핵심 원칙

### 1.1 프로젝트 목표
Synology Photos 또는 기존 공유 폴더에 보관된 사진과 동영상을 대상으로, **한국어 자연어 검색, 사진 속 글자(OCR) 검색, 유사·중복 사진 찾기, 인물별 검색, 메타데이터 복합 필터**를 하나의 반응형 웹앱(PC + 모바일)에서 빠르게 수행할 수 있는 개인용 AI 미디어 검색 엔진을 구축한다.

### 1.2 핵심 설계 원칙
1. **원본 무결성 보장 (Read-Only)**: NAS의 원본 사진/동영상 폴더는 컨테이너에 **읽기 전용(`:ro`)**으로만 마운트하며, 원본 파일을 절대 수정·이동·삭제하지 않는다.
2. **100% 로컬 프라이버시**: 사진, 동영상, 얼굴 특징점, OCR 텍스트 등 모든 데이터는 외부 AI API나 클라우드로 전송하지 않고 집 안(NAS + 로컬 PC)에서만 처리한다.
3. **하이브리드 2-모드 인덱싱**:
   - **초기 대량 분석 (1~5만 장)**: 고성능 로컬 PC(GPU 또는 멀티코어 CPU)에서 동일 AI 워커를 실행해 빠르게 인덱싱 후 NAS DB에 적재한다.
   - **일상 증분 분석 (신규 사진/동영상)**: NAS에서 상시 동작하는 경량 워커가 새로 추가된 파일만 감지해 저부하로 자동 분석한다.
4. **NAS 8GB RAM 친화적 설계**: PyTorch 전체 런타임 대신 **ONNX Runtime** 기반으로 AI 추론을 통일하고, 유휴 시간 모델 메모리 해제(Idle Unload) 및 CPU/RAM 상한을 적용해 DSM과 Synology Photos 동작에 지장을 주지 않는다.

---

## 2. 대상 환경 및 제약 조건

| 항목 | 사양 / 조건 |
|---|---|
| **NAS 하드웨어** | Synology x86_64 플러스(`+`) 모델, RAM 8GB 이상 (예: DS920+, DS923+, DS423+ 등) |
| **NAS 실행 환경** | Synology DSM + **Container Manager (Docker Compose)** |
| **미디어 규모** | 1만 ~ 5만 개 (사진 + 동영상 합산, 향후 확장 고려) |
| **원본 저장 구조** | Synology Photos 기본 경로(`/volume1/photo`, `/volume1/homes/<user>/Photos`) 또는 기존 공유 폴더 (`:ro` 마운트) |
| **지원 사진 포맷** | `JPG/JPEG`, `PNG`, `WebP`, 스마트폰 포맷 `HEIC/HEIF` |
| **지원 동영상 포맷** | `MP4`, `MOV`, `MKV`, `M4V` (키프레임 추출 기반 검색 지원) |
| **스캔 제외 대상** | 시놀로지 시스템/캐시 폴더 및 파일: `@eaDir/`, `#recycle/`, `@SynoResource`, `.DS_Store`, `Thumbs.db` |
| **사용 기기** | PC 웹 브라우저 + 스마트폰 모바일 웹 (PWA 설치 지원) |

---

## 3. 핵심 기능 사양 (Functional Requirements)

### F1. 자연어(의미) 검색 (Semantic Search)
- **입력**: 한국어 또는 영어 자연어 문장 (예: `"바닷가에서 노을 보며 웃는 강아지"`, `"눈 오는 날 가족 사진"`, `"카페 커피잔"`)
- **동작**: 쿼리 텍스트를 멀티모달 임베딩 벡터로 변환하여 이미지 및 동영상 키프레임 벡터와 코사인 유사도 검색 수행
- **출력**: 유사도 점수 순으로 정렬된 미디어 그리드(동영상은 가장 일치하는 키프레임 썸네일 및 타임스탬프 표시)

### F2. 사진·동영상 속 글자(OCR) 검색
- **대상**: 영수증, 간판, 문서, 메모, 책 표지, 화면 캡처 등 한국어 + 영어 텍스트
- **동작**:
  - 인덱싱 시 사진 및 동영상 키프레임에서 텍스트와 위치(Bounding Box) 추출
  - 부분 일치 및 오타 허용 검색 지원 (`pg_trgm` 트라이그램 인덱스)
- **UI 기능**: 상세 보기에서 추출된 OCR 텍스트 전체 확인 및 원클릭 복사 기능 제공

### F3. 유사 이미지 & 중복 사진 찾기
- **이미지로 검색 (Reverse Image Search)**: 사용자가 사진 한 장을 업로드하거나 갤러리 내 사진에서 "비슷한 사진 찾기" 클릭 시, 시각 임베딩 유사도 기반으로 비슷한 구도/장면의 사진 탐색
- **중복 사진 관리 탭**:
  - **완전 중복**: `SHA-256` 해시 100% 일치 파일 그룹화
  - **유사 중복 (연사·리사이즈)**: `pHash/dHash` + 이미지 임베딩 유사도(`>= 0.95`) 기반 그룹화
  - *원본은 읽기 전용이므로 앱에서 직접 삭제하지 않고, 중복 파일 경로 목록/비교 뷰 제공(필요 시 내보내기 스크립트 제공)*

### F4. 인물(얼굴)별 검색
- **자동 얼굴 감지 및 그룹화**: 사진/키프레임에서 얼굴을 검출하고 512차원 얼굴 임베딩을 추출해 동일 인물끼리 자동 클러스터링
- **인물 관리 UI**:
  - 자동 생성된 인물 클러스터에 사용자가 이름 지정 (예: `엄마`, `민수`)
  - 잘못 분리된 인물 병합(Merge) 및 잘못 묶인 사진 분리(Split), 불필요한 행인 얼굴 숨김 처리
- **복합 인물 검색**: 특정 인물 선택 + 자연어/날짜 조합 (예: `인물: 민수` + `"바다"` + `2025년`)

### F5. 메타데이터 복합 필터 & 통합(Hybrid) 검색
- **지원 필터**:
  - 촬영일 범위 (`EXIF DateTimeOriginal`, 없을 경우 파일 수정일)
  - GPS 위치 정보 (오프라인 역지오코딩으로 시/도·구/군 단위 태그 자동 부여 + 지도 기반 필터 확장 가능)
  - 미디어 유형 (전체 / 사진만 / 동영상만)
  - 폴더 경로 / 파일명 키워드
  - 카메라 기종 / 렌즈 정보
- **통합 검색 랭킹 (Hybrid Scoring)**:
  - 하나의 검색창에 키워드를 입력하면 **자연어 임베딩 검색 + OCR 텍스트 매칭 + 파일명/경로/위치 매칭**을 Reciprocal Rank Fusion(RRF) 또는 가중 합산으로 결합하여 결과 반환
  - 필요 시 검색 모드 탭(`통합`, `장면(AI)`, `글자(OCR)`, `파일명`)으로 필터링 가능

### F6. 동영상 키프레임 검색 & 구간 재생
- **키프레임 추출 규칙**:
  - `ffmpeg`를 이용해 장면 전환(Scene Change) 감지 또는 일정 간격(기본 3~5초, 긴 영상은 최대 키프레임 상한 예: 60개 설정)으로 대표 프레임 추출
  - 추출된 키프레임마다 타임스탬프(`timestamp_sec`)를 저장하고 사진과 동일한 AI 파이프라인(의미 임베딩 + OCR + 얼굴) 실행
- **재생 UX**: 검색 결과에서 동영상 클릭 시 해당 검색어와 가장 잘 일치한 **타임스탬프 구간으로 즉시 이동**하여 스트리밍 재생

### F7. 반응형 웹 UI (PC + 모바일 PWA)
- **메인 검색 & 갤러리**: 상단 고정 통합 검색바 + 필터 칩(인물, 날짜, 위치, 유형) + 무한 스크롤 가상화 그리드
- **라이트박스(상세 보기)**: 고해상도 미리보기/동영상 플레이어, EXIF 메타데이터, 인식된 인물 태그, OCR 텍스트 복사, 원본 경로 표시, 다운로드 버튼
- **인물 탭**: 얼굴 대표 썸네일 그리드, 이름 편집/병합
- **유사/중복 탭**: 중복 그룹 비교 뷰
- **관리/인덱싱 대시보드**: 전체 인덱싱 진행률, 대기열 상태, PC 워커 연결 상태, 실패 로그, 수동 재스캔 트리거, 야간 인덱싱 스케줄 설정

---

## 4. 시스템 아키텍처

### 4.1 전체 구성도

```mermaid
flowchart LR
    subgraph Client["사용자 기기 (PC / 스마트폰 웹)"]
        UI["반응형 웹 UI (PWA)"]
    end

    subgraph NAS["시놀로지 NAS (Container Manager / Docker)"]
        App["app 컨테이너\nFastAPI + React 정적 UI\n(검색 API / 썸네일 / 스트리밍)"]
        WorkerNAS["ml-worker 컨테이너\n(증분 감시 & 저부하 ONNX 추론)"]
        DB[("db 컨테이너\nPostgreSQL 16 + pgvector + pg_trgm")]
        Photos[/"원본 사진/동영상 폴더\n(/photos : Read-Only)"/]
        Data[/"앱 데이터 볼륨\n(썸네일 캐시 / 모델 파일)"/]
    end

    subgraph PC["로컬 PC (초기 1~5만 장 대량 분석 시에만 선택 실행)"]
        WorkerPC["pc-indexer (동일 ONNX 모델)\nGPU 또는 고성능 CPU"]
    end

    UI <-->|"HTTP/HTTPS"| App
    App <--> DB
    App -->|"읽기 전용"| Photos
    App <--> Data
    App <-->|"쿼리 텍스트 임베딩"| WorkerNAS
    WorkerNAS -->|"신규 파일 감시 (ro)"| Photos
    WorkerNAS <--> Data
    WorkerNAS -->|"메타/벡터 저장"| DB

    WorkerPC -->|"SMB 마운트 (ro)"| Photos
    WorkerPC -->|"분석 결과/썸네일 배치 전송"| App
```

### 4.2 하이브리드 2-모드 인덱싱 동작 방식

| 구분 | 초기 대량 인덱싱 (PC 모드) | 일상 증분 인덱싱 (NAS 모드) |
|---|---|---|
| **실행 위치** | 사용자 PC (Windows/macOS/Linux, GPU 또는 멀티코어 CPU) | 시놀로지 NAS (`ml-worker` 컨테이너) |
| **원본 접근** | NAS 공유 폴더 SMB 네트워크 드라이브 마운트 (`Z:\photo` 등) | Docker 볼륨 마운트 (`/photos:ro`) |
| **DB 적재 방식** | NAS의 `app` 배치 API로 메타데이터·벡터·썸네일 전송 (경로는 NAS 기준 상대경로로 정규화) | NAS 내부 Docker 네트워크로 직접 DB 저장 |
| **모델 일치 보장** | **동일한 ONNX 모델 파일 및 `model_version` 해시** 검증 (불일치 시 시작 차단) | 동일 |
| **예상 속도 (3만 장 기준)** | RTX 급 GPU: 약 20~60분 / 일반 PC CPU: 약 3~6시간 | 일일 신규 50~200장: 수 분 내 자동 완료 |

### 4.3 NAS 8GB RAM 최적화 전략
1. **ONNX Runtime 단일화**: PyTorch/TensorFlow 대신 `onnxruntime`만 사용하여 컨테이너 이미지 크기와 기본 메모리 점유를 최소화한다.
2. **유휴 시 모델 메모리 언로드 (Idle Unload)**:
   - 평상시 검색 대기 상태에서는 가벼운 텍스트 인코더(또는 온디맨드 로드)만 유지해 유휴 메모리 **~600MB ~ 1.2GB** 수준을 목표로 한다.
   - 인덱싱 시에만 비전/OCR/얼굴 모델을 순차 로드하고, 작업 종료 후 일정 시간(예: 5분) 미사용 시 메모리에서 해제한다.
3. **리소스 상한 및 야간 스케줄링**:
   - Docker Compose에서 `mem_limit` 및 `OMP_NUM_THREADS=2` 설정으로 NAS CPU 100% 점유 방지
   - 대량 신규 사진(예: 여행 후 500장 업로드)은 **지정된 야간 시간대(예: 새벽 02:00~06:00)**에만 처리하도록 옵션 제공

---

## 5. 기술 스택 및 AI 모델 선정

### 5.1 AI 모델 구성 (100% 로컬 · ONNX 기반)

| 기능 | 추천 모델 (1순위) | 대안 모델 | 선정 이유 |
|---|---|---|---|
| **자연어 + 유사 이미지 검색** | **SigLIP 2 Base** (`siglip2-base-patch16-256` 또는 `384`, ONNX FP16/INT8) | Multilingual-CLIP (`XLM-R + ViT-B-32`) | 다국어(한국어) 이해도가 뛰어나고, 단일 모델로 텍스트→이미지 및 이미지→이미지 검색 동시 지원 |
| **한국어/영어 OCR** | **RapidOCR** (PaddleOCR v4 Korean ONNX) | EasyOCR (무거움) | PyTorch 불필요, CPU 추론 속도가 매우 빠르며 한국어 간판/영수증 인식률 우수 |
| **얼굴 감지 & 인식** | **InsightFace** (`buffalo_s` 경량 / `buffalo_l` 고정밀, ONNX) | FaceNet | ONNX 네이티브 지원, 512차원 임베딩 품질과 클러스터링 정확도 검증됨 |
| **얼굴 클러스터링** | **HDBSCAN / DBSCAN** (scikit-learn / hdbscan) | Agglomerative Clustering | 인물 수를 미리 지정하지 않고 자동 군집화 가능, 노이즈(행인) 분리 유리 |
| **중복 감지** | **SHA-256** + **pHash (`imagehash`)** + SigLIP 유사도 | dHash | 완전 중복과 리사이즈/연사 중복을 모두 빠르게 식별 |

### 5.2 소프트웨어 스택

| 레이어 | 기술 스택 | 비고 |
|---|---|---|
| **백엔드 API** | Python 3.11 + **FastAPI** + SQLAlchemy + Asyncpg | 비동기 I/O, 자동 OpenAPI 문서, 경량 |
| **프론트엔드 UI** | **React + Vite + TypeScript + Tailwind CSS** (PWA) | 정적 빌드 후 FastAPI/Nginx에서 단일 서빙 |
| **데이터베이스** | **PostgreSQL 16 + `pgvector` + `pg_trgm`** | 1개 DB로 벡터(HNSW) + 한글 부분검색 + EXIF SQL 복합필터 통합 |
| **미디어 처리** | `Pillow` + `pillow-heif` (HEIC), `FFmpeg` (동영상 키프레임/트랜스코딩), `exifread` | 웹 호환 WebP 썸네일 생성 (예: 400px 그리드용 / 1600px 미리보기용) |
| **오프라인 역지오코딩** | `reverse_geocoder` + 국내 행정구역 매핑 데이터 | 외부 지도 API 호출 없이 GPS 좌표 → 시/구/동 변환 |
| **컨테이너 배포** | Docker + **Docker Compose** (Synology Container Manager) | 총 3개 컨테이너 (`db`, `app`, `ml-worker`) |

### 5.3 예상 리소스 사용량 (사진 3만 장 + 동영상 1천 개 기준)
- **디스크 (앱 데이터 + DB + 썸네일)**:
  - WebP 썸네일(장당 ~30KB): 약 1~2GB
  - PostgreSQL + 벡터 인덱스(3~5만 프레임 + 얼굴 벡터): 약 500MB ~ 1.5GB
  - ONNX AI 모델 캐시: 약 1.5 ~ 2.5GB
  - **총 필요 여유 공간**: 약 **5 ~ 10GB** (SSD 캐시 또는 고속 볼륨 권장)
- **RAM 사용량 (NAS)**:
  - 유휴/검색 시: **약 0.8 ~ 1.5GB**
  - NAS 증분 인덱싱 시 피크: **약 2.5 ~ 3.5GB** (`mem_limit`으로 최대 4GB 이하 제한)

---

## 6. 데이터베이스 스키마 설계 (핵심 테이블)

```sql
-- 1. 원본 미디어 파일 정보
CREATE TABLE media_items (
    id              BIGSERIAL PRIMARY KEY,
    rel_path        TEXT UNIQUE NOT NULL,        -- 원본 폴더 기준 상대 경로 (PC/NAS 공통 키)
    file_name       TEXT NOT NULL,
    media_type      VARCHAR(10) NOT NULL,        -- 'image' | 'video'
    file_size       BIGINT NOT NULL,
    mtime_epoch     BIGINT NOT NULL,             -- 변경 감지용 수정 시각
    sha256          CHAR(64),                    -- 완전 중복 판별
    phash           VARCHAR(32),                 -- 시각적 중복 판별
    width           INT,
    height          INT,
    duration_sec    REAL,                        -- 동영상 길이
    taken_at        TIMESTAMPTZ,                 -- EXIF 촬영 시각
    gps_lat         DOUBLE PRECISION,
    gps_lon         DOUBLE PRECISION,
    location_text   TEXT,                        -- 오프라인 역지오코딩 결과 (예: "서울특별시 마포구")
    camera_model    TEXT,
    thumb_path      TEXT,                        -- 생성된 WebP 썸네일 상대경로
    index_status    VARCHAR(20) DEFAULT 'pending', -- pending | done | error | deleted
    model_version   VARCHAR(64),                 -- 인덱싱에 사용된 모델 버전
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- 2. 프레임별 시각 임베딩 (사진 = 1행, 동영상 = 키프레임 수만큼 N행)
CREATE TABLE media_frames (
    id              BIGSERIAL PRIMARY KEY,
    media_id        BIGINT REFERENCES media_items(id) ON DELETE CASCADE,
    frame_index     INT DEFAULT 0,
    timestamp_sec   REAL DEFAULT 0,              -- 동영상 타임스탬프 (초)
    frame_thumb     TEXT,                        -- 키프레임 썸네일 경로
    embedding       vector(768)                  -- SigLIP 2 Base 차원에 맞춰 조정
);
-- HNSW 벡터 검색 인덱스
CREATE INDEX idx_media_frames_embedding ON media_frames
    USING hnsw (embedding vector_cosine_ops);

-- 3. OCR 추출 텍스트
CREATE TABLE ocr_texts (
    id              BIGSERIAL PRIMARY KEY,
    media_id        BIGINT REFERENCES media_items(id) ON DELETE CASCADE,
    frame_id        BIGINT REFERENCES media_frames(id) ON DELETE CASCADE,
    full_text       TEXT NOT NULL,
    blocks_json     JSONB                        -- 텍스트별 좌표/신뢰도
);
CREATE INDEX idx_ocr_full_text_trgm ON ocr_texts
    USING gin (full_text gin_trgm_ops);

-- 4. 인물 그룹 & 감지된 얼굴
CREATE TABLE people (
    id              BIGSERIAL PRIMARY KEY,
    name            TEXT,                        -- 사용자 지정 이름 (미지정 시 NULL)
    cover_face_id   BIGINT,
    is_hidden       BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE faces (
    id              BIGSERIAL PRIMARY KEY,
    media_id        BIGINT REFERENCES media_items(id) ON DELETE CASCADE,
    frame_id        BIGINT REFERENCES media_frames(id) ON DELETE CASCADE,
    person_id       BIGINT REFERENCES people(id) ON DELETE SET NULL,
    bbox_json       JSONB NOT NULL,              -- [x1, y1, x2, y2]
    det_score       REAL,
    face_thumb      TEXT,
    embedding       vector(512)                  -- InsightFace 512d 벡터
);
CREATE INDEX idx_faces_embedding ON faces
    USING hnsw (embedding vector_cosine_ops);
```

---

## 7. 주요 REST API 명세 (요약)

| 메서드 | 엔드포인트 | 설명 |
|---|---|---|
| `POST` | `/api/search` | 통합 검색 (`query`, `mode`, `person_ids`, `date_from`, `date_to`, `location`, `media_type`, `page`) |
| `POST` | `/api/search/by-image` | 이미지 업로드 또는 `media_id` 기반 유사 이미지 검색 |
| `GET` | `/api/media/{id}` | 미디어 상세 정보 (EXIF, OCR 텍스트, 인물 목록, 원본 상대경로) |
| `GET` | `/api/media/{id}/thumbnail` | WebP 썸네일 반환 (강력한 브라우저 캐시 헤더 포함) |
| `GET` | `/api/media/{id}/stream` | 원본 사진 또는 동영상 HTTP Range 스트리밍 |
| `GET` | `/api/people` | 인물 목록 및 사진 수 조회 |
| `PATCH` | `/api/people/{id}` | 인물 이름 변경 / 숨김 처리 |
| `POST` | `/api/people/merge` | 복수 인물 클러스터 병합 |
| `GET` | `/api/duplicates` | 완전 중복 / 유사 중복 그룹 조회 |
| `GET` | `/api/indexer/status` | 전체 인덱싱 진행률, 대기 수, 워커 상태 조회 |
| `POST` | `/api/indexer/scan` | NAS 증분 스캔 수동 트리거 |
| `POST` | `/api/indexer/ingest` | PC 대량 워커가 분석 결과(메타/벡터/OCR/얼굴/썸네일)를 배치 업로드하는 엔드포인트 |

---

## 8. 시놀로지 NAS 배포 및 실행 방안

### 8.1 NAS 폴더 구조 예시
```text
/volume1/docker/ai-photo-search/
├── docker-compose.yml
├── .env
├── db-data/          # PostgreSQL 데이터 볼륨
├── app-data/
│   ├── thumbnails/   # 생성된 WebP 썸네일
│   └── models/       # 다운로드된 ONNX 모델 캐시 (재시작 시 재다운로드 방지)
```
원본 사진 폴더는 기존 경로 그대로 읽기 전용 연결:
- 예: `/volume1/photo:/photos/shared:ro`
- 예: `/volume1/homes/사용자명/Photos:/photos/personal:ro`

### 8.2 `docker-compose.yml` 설계 초안
```yaml
services:
  db:
    image: pgvector/pgvector:pg16
    container_name: photo-ai-db
    restart: unless-stopped
    environment:
      POSTGRES_DB: photoai
      POSTGRES_USER: photoai
      POSTGRES_PASSWORD: ${DB_PASSWORD}
    volumes:
      - ./db-data:/var/lib/postgresql/data
    mem_limit: 1g

  ml-worker:
    image: ghcr.io/<your-id>/nas-photo-ai-worker:latest
    container_name: photo-ai-worker
    restart: unless-stopped
    depends_on:
      - db
    environment:
      DATABASE_URL: postgresql://photoai:${DB_PASSWORD}@db:5432/photoai
      PHOTOS_ROOT: /photos
      DATA_DIR: /data
      OMP_NUM_THREADS: 2
      IDLE_UNLOAD_SECONDS: 300
      INDEX_SCHEDULE_WINDOW: "02:00-06:00"  # 선택: 야간 전용 모드
    volumes:
      - /volume1/photo:/photos/shared:ro
      - ./app-data:/data
    cpus: 2.0
    mem_limit: 3.5g

  app:
    image: ghcr.io/<your-id>/nas-photo-ai-app:latest
    container_name: photo-ai-app
    restart: unless-stopped
    depends_on:
      - db
      - ml-worker
    ports:
      - "8765:8000"
    environment:
      DATABASE_URL: postgresql://photoai:${DB_PASSWORD}@db:5432/photoai
      ML_WORKER_URL: http://ml-worker:8001
      PHOTOS_ROOT: /photos
      DATA_DIR: /data
      ADMIN_PASSWORD_HASH: ${ADMIN_PASSWORD_HASH}
      INGEST_API_KEY: ${INGEST_API_KEY}
    volumes:
      - /volume1/photo:/photos/shared:ro
      - ./app-data:/data
    mem_limit: 1g
```

### 8.3 시놀로지 NAS에 올리는 2가지 빌드/배포 방법
1. **방법 A — GitHub Actions 자동 빌드 + Container Manager 배포 (가장 깔끔, 추천)**
   - 로컬 PC에서 코드를 GitHub에 `git push`
   - GitHub Actions가 자동으로 `linux/amd64` Docker 이미지를 빌드해 GHCR(GitHub Container Registry)에 업로드
   - 시놀로지 **Container Manager → 프로젝트**에서 `docker-compose.yml` 불러와 원클릭 실행/업데이트
2. **방법 B — NAS 직접 빌드 또는 PC에서 이미지 추출 (`docker save/load`)**
   - PC에서 `docker build` 후 이미지를 파일(`.tar`)로 저장해 NAS에 복사하거나, NAS SSH에서 `docker compose up -d --build` 실행

### 8.4 초기 대량 인덱싱 (PC 워커 실행 흐름)
1. Windows 탐색기에서 NAS 사진 폴더를 네트워크 드라이브(예: `Z:\`)로 연결 (읽기 전용 계정 권장)
2. PC에서 CLI 또는 Docker 실행:
   ```powershell
   # 예시: PC에서 GPU/멀티코어 CPU로 NAS 사진 대량 분석 후 NAS 서버로 전송
   python -m pc_indexer `
     --photos-root "Z:\" `
     --nas-url "http://192.168.0.x:8765" `
     --api-key "<INGEST_API_KEY>" `
     --device auto
   ```
3. 완료 후에는 PC 워커를 끄고, 이후 추가되는 사진/동영상은 NAS의 `ml-worker`가 자동으로 증분 인덱싱

### 8.5 보안 및 접근 방식
- 기본: 가정 내 내부망(`http://NAS_IP:8765`) + 간단한 JWT 로그인 보호
- 외부 접속이 필요해질 경우:
  - **추천**: **Tailscale**(시놀로지 패키지 센터 공식 지원) — 포트포워딩 없이 안전하게 스마트폰/외부 접속
  - **대안**: DSM **제어판 → 로그인 포털 → 역방향 프록시** + Let's Encrypt HTTPS 인증서

---

## 9. 단계별 개발 로드맵 (MVP → 완성)

처음부터 모든 기능을 한 번에 만들기보다, **동작하는 최소 버전을 먼저 NAS에 띄워 검증**한 뒤 단계적으로 기능을 붙이는 전략을 사용한다.

| 단계 | 목표 및 산출물 | 검증 기준 |
|---|---|---|
| **Phase 1 (MVP)** | Docker Compose 3-컨테이너 뼈대 + 파일 스캐너(`JPG/HEIC/MP4`) + WebP 썸네일 + **SigLIP 2 자연어 검색** + 기본 웹 갤러리 | NAS에 배포 후 샘플 사진 100장으로 한국어 검색 정상 동작 확인 |
| **Phase 2 (OCR & 필터)** | **RapidOCR 한국어 텍스트 추출** + EXIF 날짜/GPS 오프라인 역지오코딩 + 하이브리드 검색 랭킹 + 상세 뷰 | 영수증/간판 글자 검색 및 `"날짜 + 장소 + 키워드"` 복합 검색 동작 |
| **Phase 3 (인물 & 중복)** | **InsightFace 얼굴 검출/클러스터링** + 인물 이름 편집/병합 UI + 이미지 유사 검색 + SHA-256/pHash 중복 뷰 | 인물별 사진 필터링 및 연사/중복 사진 그룹 확인 |
| **Phase 4 (PC 워커 & 완성)** | **PC 대량 인덱서 CLI/Docker** (GPU 가속 지원) + 동영상 키프레임 타임스탬프 점프 재생 + 야간 스케줄러 + 모바일 PWA | 실제 1~5만 장 전체 인덱싱 완료 및 모바일에서 쾌적한 검색 확인 |
