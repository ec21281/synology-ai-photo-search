# PC 고속 대량 인덱서 사용 가이드 (Phase 4)

시놀로지 NAS CPU로 1만~5만 장을 처음 분석하면 며칠이 걸릴 수 있습니다.  
이 도구를 Windows PC에서 한 번 실행하면 **SigLIP 2 + 한국어 OCR + 얼굴 인식 + GPS 위치 + 썸네일**을 PC의 고성능 CPU/GPU로 빠르게 처리한 뒤 NAS로 전송합니다.

- **이어하기(Resume) 자동 지원**: 중간에 `Ctrl+C`로 끄고 다음 날 다시 실행해도 이미 완료된 사진은 자동으로 건너뜁니다.
- **원본 안전**: NAS 사진 폴더를 읽기만 하며 원본 파일은 절대 건드리지 않습니다.

---

## 사전 준비 (최초 1회)
1. Windows PC에 **Python 3.11** 설치 ([python.org](https://www.python.org/downloads/windows/) — 설치 시 **`Add python.exe to PATH`** 체크 필수)
   *(동영상도 PC에서 분석하려면 `winget install Gyan.FFmpeg`로 FFmpeg도 함께 설치하세요.)*
2. Windows 탐색기에서 NAS 사진 폴더를 네트워크 드라이브(예: `Z:\`)로 연결합니다.
   *(또는 `\\시놀로지IP\photo` 경로를 그대로 써도 됩니다.)*
3. 시놀로지 NAS의 `photo-ai-worker`는 PC 작업 중 잠시 중지하거나, `.env`의 `INDEX_SCHEDULE_WINDOW=02:00-06:00`으로 설정해 두면 좋습니다.

---

## 실행 방법 (PowerShell)

```powershell
cd C:\Users\DS\.gemini\antigravity\scratch\synology-ai-photo-search\pc_indexer

# 일반 멀티코어 CPU로 실행
.\setup_and_run.ps1 -PhotosRoot "Z:\" -NasUrl "http://192.168.0.x:8765" -ApiKey "NAS의_INGEST_API_KEY"

# Windows GPU(NVIDIA / AMD / Intel 내장GPU 모두 지원)로 더 빠르게 실행하려면:
.\setup_and_run.ps1 -PhotosRoot "Z:\" -NasUrl "http://192.168.0.x:8765" -ApiKey "NAS의_INGEST_API_KEY" -UseDirectML
```

작업이 끝나면 자동으로 NAS에 **인물(얼굴) 그룹화**를 요청하며, 이후 새로 찍은 사진들만 NAS가 자동으로 증분 분석합니다!
