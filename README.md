# 시놀로지 NAS AI 사진·동영상 검색기 (Full v2 — Phase 1~4 완료)

시놀로지 NAS(x86_64 `+` 모델, RAM 8GB 이상)에 보관된 사진·동영상을 **외부 전송 없이 100% 로컬 AI**로 검색하는 Docker 웹 애플리케이션입니다.

> 상세 아키텍처는 [SPEC.md](./SPEC.md), PC 대량 고속 분석 방법은 [pc_indexer/README.md](./pc_indexer/README.md)를 참고하세요.

---

## 구현된 전체 기능 (Phase 1 ~ 4)
- **원본 읽기 전용 연동 (`:ro`)**: 시놀로지 `@eaDir`, `#recycle` 시스템 폴더 자동 제외, 원본 파일 무변경 보장
- **한국어/영어 자연어 검색**: `SigLIP 2 Base (ONNX INT8)` + `pgvector` HNSW 벡터 검색
- **사진 속 글자(OCR) 검색**: `RapidOCR (Korean ONNX)`로 영수증·간판·문서 텍스트 자동 추출 및 검색/복사
- **인물(얼굴)별 검색 & 관리**: `InsightFace (buffalo_s ONNX)` + 자동 클러스터링, 인물 이름 지정·병합·숨김, `"특정 인물 + 자연어 + 날짜"` 복합 검색
- **유사 이미지 & 중복 파일 관리**: 사진 업로드 검색, 비슷한 사진 찾기, 완전 중복(`SHA-256`) 및 유사 중복(`pHash`) 비교 탭
- **오프라인 GPS 위치 태그**: 외부 API 호출 없이 EXIF 좌표를 국내 시/도·지역명으로 자동 변환해 위치 필터 검색
- **동영상 키프레임 검색 & 구간 이동**: `FFmpeg` 키프레임 분석 후 일치하는 타임스탬프로 바로 이동 재생
- **하이브리드 2-모드 인덱싱**: 초기 1~5만 장은 [pc_indexer](./pc_indexer/README.md)로 PC CPU/GPU에서 고속 분석·전송(이어하기 지원), 이후 신규 사진만 NAS가 저부하 증분 처리

---

## 시놀로지 NAS 업데이트 / 최초 실행 방법 (Container Manager)

1. File Station에서 `/docker/ai-photo-search` 폴더 안에 아래 구조를 준비합니다:
   - `db-data/` (빈 폴더 미리 생성 필수)
   - `app-data/` (빈 폴더 미리 생성 필수)
   - `db/init.sql`
   - `docker-compose.yml`
   - `.env` (`.env.example` 참고 — `DB_PASSWORD`, `INGEST_API_KEY`는 영문+숫자만 권장)
2. **Container Manager → 프로젝트 → `ai-photo-search`**:
   - 최초 실행 시 **빌드/시작**, 이후 코드가 업데이트되면 **이미지 업데이트 후 다시 빌드**를 누릅니다.
3. 브라우저(PC 또는 스마트폰)에서 `http://<시놀로지_IP>:8765` 접속!

---

## 초기 대량 사진(1~5만 장) 빠르게 분석하기
NAS CPU로 전체를 처음 분석하면 오래 걸리므로, [pc_indexer/README.md](./pc_indexer/README.md) 안내에 따라 Windows PC에서 한 번 돌리는 것을 강력히 추천합니다!
