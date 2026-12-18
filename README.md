# 시놀로지 NAS AI 사진·동영상 검색기 (Phase 1 MVP)

시놀로지 NAS(x86_64 `+` 모델, RAM 8GB 이상)에 보관된 사진·동영상을 **외부 전송 없이 100% 로컬 AI(SigLIP 2 ONNX)**로 검색하는 Docker 웹 애플리케이션입니다.

> 상세 설계 및 Phase 2~4 로드맵은 [SPEC.md](./SPEC.md)를 참고하세요.

---

## 현재 구현된 기능 (Phase 1 MVP)
- **원본 읽기 전용 연동 (`:ro`)**: 시놀로지 `@eaDir`, `#recycle` 시스템 폴더 자동 제외, 원본 파일 무변경 보장
- **한국어/영어 자연어 검색**: `SigLIP 2 Base (ONNX INT8)` + `pgvector` HNSW 벡터 검색
- **이미지 유사 검색**: 사진 업로드로 찾기 + 갤러리 상세 화면에서 "비슷한 사진 찾기"
- **다양한 미디어 포맷 지원**: `JPG`, `PNG`, `WebP`, 아이폰/갤럭시 `HEIC/HEIF`(브라우저 미리보기 자동 변환), 동영상(`MP4`, `MOV`, `MKV`)
- **동영상 키프레임 검색 & 구간 이동**: 검색어와 가장 일치하는 장면의 타임스탬프로 바로 이동 재생
- **메타데이터 필터**: 미디어 유형, 촬영 날짜 범위, 폴더 경로, 파일명 통합 검색
- **NAS 8GB RAM 최적화**: PyTorch 미사용, 5분 유휴 시 모델 메모리 자동 해제(`IDLE_UNLOAD_SECONDS`), 야간 전용 스케줄 옵션
- **반응형 웹 UI (PC + 스마트폰 PWA)** 및 선택적 비밀번호 로그인

---

## 방법 1. 내 PC에서 먼저 테스트하기 (Docker Desktop 필요)

1. 환경 변수 파일 생성:
   ```powershell
   Copy-Item .env.example .env
   ```
2. `.env` 파일을 열어 `DB_PASSWORD`를 바꾸고, 테스트할 사진 20~50장이 들어있는 폴더를 `NAS_PHOTOS_PATH=./sample-photos`로 지정합니다.
3. 로컬 빌드 및 실행:
   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
   ```
4. 브라우저에서 `http://localhost:8765` 접속 → 우측 상단 **스캔** 버튼 클릭!
   *(최초 1회 실행 시 `app-data/models/`에 SigLIP 2 ONNX 모델을 자동 다운로드합니다.)*

---

## 방법 2. 시놀로지 NAS에 배포하기 (Container Manager)

### A. GitHub Actions로 시놀로지용 Docker 이미지 자동 빌드 (추천)
1. 이 프로젝트 폴더를 본인 GitHub 저장소에 `push`합니다.
2. GitHub 저장소의 **Actions** 탭에서 `Build & Push Synology Docker Images` 워크플로우가 완료될 때까지 기다립니다.
   *(완료되면 `ghcr.io/<깃허브아이디>/nas-photo-ai-app:latest` 와 `nas-photo-ai-worker:latest`가 생성됩니다. 비공개 저장소라면 GitHub Packages 설정에서 패키지를 공개하거나 NAS에서 GHCR 로그인을 해 주세요.)*

### B. 시놀로지 DSM에서 실행
1. DSM **패키지 센터**에서 **Container Manager** 설치
2. File Station에서 `/volume1/docker/ai-photo-search` 폴더 생성 후 아래 3개 파일 복사:
   - `docker-compose.yml`
   - `db/init.sql` *(폴더 구조 유지: `/volume1/docker/ai-photo-search/db/init.sql`)*
   - `.env` (`.env.example`을 복사해 아래 항목 수정)
     - `GHCR_OWNER`: 본인 GitHub 아이디(소문자)
     - `DB_PASSWORD`: 원하는 비밀번호
     - `NAS_PHOTOS_PATH`: 실제 사진 폴더 (예: `/volume1/photo` 또는 `/volume1/homes/사용자명/Photos`)
     - `APP_PASSWORD`: 웹 접속 비밀번호 (원할 경우 입력)
3. **Container Manager → 프로젝트 → 생성**:
   - 경로: `/volume1/docker/ai-photo-search`
   - 기존 `docker-compose.yml` 사용 선택 후 빌드/실행
4. 브라우저(PC 또는 스마트폰)에서 `http://<시놀로지_IP>:8765`로 접속!

---

## 다음 단계 (Phase 2 ~ 4 예정)
- **Phase 2**: 한국어/영어 사진 속 글자(OCR) 검색 (`RapidOCR ONNX`) + 오프라인 GPS 시/구/동 역지오코딩
- **Phase 3**: 인물(얼굴) 자동 그룹화·이름 지정 (`InsightFace ONNX`) + 완전/유사 중복 사진 관리 탭
- **Phase 4**: 초기 1~5만 장 고속 처리용 **PC 대량 인덱서 CLI** (GPU 지원) 완성
