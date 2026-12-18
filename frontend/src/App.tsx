import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Camera,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  EyeOff,
  FileText,
  Film,
  Image as ImageIcon,
  Layers,
  Loader2,
  Lock,
  MapPin,
  Merge,
  Pencil,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Upload,
  Users,
  X,
} from "lucide-react";
import {
  clusterPeople,
  DuplicatesResponse,
  getAuthMe,
  getDuplicates,
  getFaceThumbUrl,
  getIndexerStatus,
  getMediaDetail,
  getPreviewUrl,
  getStreamUrl,
  getThumbUrl,
  IndexerStatusResponse,
  listPeople,
  login,
  MediaDetail,
  MediaItem,
  mergePeople,
  PersonItem,
  searchByImage,
  searchMedia,
  searchSimilar,
  triggerScan,
  updatePerson,
} from "./api";

type ActiveTab = "gallery" | "people" | "duplicates";
type SearchMode = "hybrid" | "semantic" | "ocr" | "filename";

function formatDuration(sec: number | null): string {
  if (!sec || sec <= 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function formatDate(iso: string | null): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("ko-KR", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export default function App() {
  // Auth
  const [authChecked, setAuthChecked] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [passwordInput, setPasswordInput] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);

  // Navigation tab
  const [activeTab, setActiveTab] = useState<ActiveTab>("gallery");

  // Search & Filter state
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [mediaType, setMediaType] = useState<"all" | "image" | "video">("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [folder, setFolder] = useState("");
  const [locationFilter, setLocationFilter] = useState("");
  const [selectedPersonIds, setSelectedPersonIds] = useState<number[]>([]);
  const [showFilters, setShowFilters] = useState(false);
  const [activeContextLabel, setActiveContextLabel] = useState<string | null>(null);

  // Gallery Results
  const [items, setItems] = useState<MediaItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // People state
  const [people, setPeople] = useState<PersonItem[]>([]);
  const [peopleLoading, setPeopleLoading] = useState(false);
  const [editingPersonId, setEditingPersonId] = useState<number | null>(null);
  const [editingName, setEditingName] = useState("");
  const [mergeMode, setMergeMode] = useState(false);
  const [mergeSelectedIds, setMergeSelectedIds] = useState<number[]>([]);
  const [clusteringBusy, setClusteringBusy] = useState(false);

  // Duplicates state
  const [duplicates, setDuplicates] = useState<DuplicatesResponse | null>(null);
  const [duplicatesLoading, setDuplicatesLoading] = useState(false);

  // Indexer status
  const [status, setStatus] = useState<IndexerStatusResponse | null>(null);
  const [scanningTrigger, setScanningTrigger] = useState(false);

  // Lightbox
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const [detail, setDetail] = useState<MediaDetail | null>(null);
  const [copiedPath, setCopiedPath] = useState(false);
  const [copiedOcr, setCopiedOcr] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const imageInputRef = useRef<HTMLInputElement | null>(null);

  const pageSize = 60;

  useEffect(() => {
    getAuthMe()
      .then((res) => {
        setAuthenticated(res.authenticated);
        setAuthChecked(true);
      })
      .catch(() => {
        setAuthenticated(true);
        setAuthChecked(true);
      });
  }, []);

  const refreshStatus = useCallback(async () => {
    try {
      const s = await getIndexerStatus();
      setStatus(s);
    } catch {
      // ignore transient error
    }
  }, []);

  const refreshPeople = useCallback(async () => {
    setPeopleLoading(true);
    try {
      const res = await listPeople();
      setPeople(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "인물 목록을 불러오지 못했습니다.");
    } finally {
      setPeopleLoading(false);
    }
  }, []);

  const refreshDuplicates = useCallback(async () => {
    setDuplicatesLoading(true);
    try {
      const res = await getDuplicates();
      setDuplicates(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "중복 목록을 불러오지 못했습니다.");
    } finally {
      setDuplicatesLoading(false);
    }
  }, []);

  const runSearch = useCallback(
    async (
      targetPage = 1,
      append = false,
      overrides?: { person_ids?: number[]; query?: string }
    ) => {
      setLoading(true);
      setError(null);
      if (!append) setActiveContextLabel(null);
      const q = overrides?.query !== undefined ? overrides.query : query;
      const pIds = overrides?.person_ids !== undefined ? overrides.person_ids : selectedPersonIds;
      try {
        const res = await searchMedia({
          query: q,
          mode,
          media_type: mediaType,
          date_from: dateFrom || undefined,
          date_to: dateTo || undefined,
          folder: folder || undefined,
          location: locationFilter || undefined,
          person_ids: pIds,
          page: targetPage,
          page_size: pageSize,
        });
        setTotal(res.total);
        setPage(res.page);
        setItems((prev) => (append ? [...prev, ...res.items] : res.items));
      } catch (err) {
        setError(err instanceof Error ? err.message : "검색 중 오류가 발생했습니다.");
      } finally {
        setLoading(false);
      }
    },
    [query, mode, mediaType, dateFrom, dateTo, folder, locationFilter, selectedPersonIds]
  );

  // Initial load after auth
  useEffect(() => {
    if (!authChecked || !authenticated) return;
    runSearch(1, false);
    refreshStatus();
    refreshPeople();
  }, [authChecked, authenticated]); // eslint-disable-line react-hooks/exhaustive-deps

  // Load tab data on switch
  useEffect(() => {
    if (!authenticated) return;
    if (activeTab === "people") refreshPeople();
    if (activeTab === "duplicates") refreshDuplicates();
  }, [activeTab, authenticated, refreshPeople, refreshDuplicates]);

  // Poll indexer status
  useEffect(() => {
    if (!authenticated) return;
    const interval = status?.worker?.is_scanning ? 3000 : 15000;
    const timer = window.setInterval(() => {
      refreshStatus();
    }, interval);
    return () => window.clearInterval(timer);
  }, [authenticated, status?.worker?.is_scanning, refreshStatus]);

  const selectedItem = selectedIndex !== null ? items[selectedIndex] ?? null : null;
  useEffect(() => {
    if (!selectedItem) {
      setDetail(null);
      return;
    }
    setCopiedPath(false);
    setCopiedOcr(false);
    getMediaDetail(selectedItem.id)
      .then(setDetail)
      .catch(() => setDetail(null));
  }, [selectedItem]);

  useEffect(() => {
    if (selectedIndex === null) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelectedIndex(null);
      if (e.key === "ArrowLeft") setSelectedIndex((idx) => (idx && idx > 0 ? idx - 1 : idx));
      if (e.key === "ArrowRight")
        setSelectedIndex((idx) => (idx !== null && idx < items.length - 1 ? idx + 1 : idx));
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selectedIndex, items.length]);

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    try {
      await login(passwordInput);
      setAuthenticated(true);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "로그인 실패");
    }
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setActiveTab("gallery");
    runSearch(1, false);
  };

  const handleImageUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    e.target.value = "";
    setActiveTab("gallery");
    setLoading(true);
    setError(null);
    try {
      const res = await searchByImage(file);
      setItems(res.items);
      setTotal(res.total);
      setPage(1);
      setActiveContextLabel(`이미지 검색: ${file.name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "이미지 검색 실패");
    } finally {
      setLoading(false);
    }
  };

  const handleFindSimilar = async (item: MediaItem) => {
    setSelectedIndex(null);
    setActiveTab("gallery");
    setLoading(true);
    setError(null);
    try {
      const res = await searchSimilar(item.id);
      setItems(res.items);
      setTotal(res.total);
      setPage(1);
      setActiveContextLabel(`비슷한 사진: ${item.file_name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "유사 사진 검색 실패");
    } finally {
      setLoading(false);
    }
  };

  const handleFilterByPerson = (personId: number) => {
    const nextIds = selectedPersonIds.includes(personId)
      ? selectedPersonIds
      : [...selectedPersonIds, personId];
    setSelectedPersonIds(nextIds);
    setSelectedIndex(null);
    setActiveTab("gallery");
    runSearch(1, false, { person_ids: nextIds });
  };

  const handleRemovePersonFilter = (personId: number) => {
    const nextIds = selectedPersonIds.filter((id) => id !== personId);
    setSelectedPersonIds(nextIds);
    runSearch(1, false, { person_ids: nextIds });
  };

  const handleSavePersonName = async (personId: number) => {
    try {
      await updatePerson(personId, { name: editingName });
      setEditingPersonId(null);
      await refreshPeople();
    } catch (err) {
      setError(err instanceof Error ? err.message : "이름 저장 실패");
    }
  };

  const handleHidePerson = async (personId: number) => {
    try {
      await updatePerson(personId, { is_hidden: true });
      await refreshPeople();
    } catch (err) {
      setError(err instanceof Error ? err.message : "인물 숨김 실패");
    }
  };

  const handleConfirmMerge = async () => {
    if (mergeSelectedIds.length < 2) return;
    const [targetId, ...sourceIds] = mergeSelectedIds;
    try {
      await mergePeople(targetId, sourceIds);
      setMergeMode(false);
      setMergeSelectedIds([]);
      await refreshPeople();
    } catch (err) {
      setError(err instanceof Error ? err.message : "인물 병합 실패");
    }
  };

  const handleClusterNow = async () => {
    setClusteringBusy(true);
    try {
      await clusterPeople();
      await refreshPeople();
      await refreshStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "인물 재그룹화 실패");
    } finally {
      setClusteringBusy(false);
    }
  };

  const handleTriggerScan = async () => {
    setScanningTrigger(true);
    try {
      await triggerScan();
      await refreshStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "스캔 시작 실패");
    } finally {
      setScanningTrigger(false);
    }
  };

  const copyText = async (text: string, which: "path" | "ocr") => {
    try {
      await navigator.clipboard.writeText(text);
      if (which === "path") {
        setCopiedPath(true);
        setTimeout(() => setCopiedPath(false), 1800);
      } else {
        setCopiedOcr(true);
        setTimeout(() => setCopiedOcr(false), 1800);
      }
    } catch {
      // clipboard unavailable on plain HTTP LAN
    }
  };

  const getPersonLabel = (pid: number): string => {
    const found = people.find((p) => p.id === pid);
    return found?.name || `인물 #${pid}`;
  };

  if (!authChecked) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-950 text-slate-400">
        <Loader2 className="w-6 h-6 animate-spin" />
      </div>
    );
  }

  if (!authenticated) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-950 px-4">
        <form
          onSubmit={handleLoginSubmit}
          className="w-full max-w-sm rounded-2xl border border-slate-800 bg-slate-900/90 p-6 shadow-2xl space-y-4"
        >
          <div className="flex items-center gap-2 text-sky-400">
            <Lock className="w-5 h-5" />
            <h1 className="text-lg font-semibold text-white">NAS AI 사진 검색</h1>
          </div>
          <p className="text-sm text-slate-400">접속 비밀번호를 입력해 주세요.</p>
          <input
            type="password"
            value={passwordInput}
            onChange={(e) => setPasswordInput(e.target.value)}
            placeholder="비밀번호"
            className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white focus:border-sky-500 focus:outline-none"
            autoFocus
          />
          {authError && <p className="text-xs text-rose-400">{authError}</p>}
          <button
            type="submit"
            className="w-full rounded-xl bg-sky-600 hover:bg-sky-500 py-2.5 text-sm font-medium text-white transition"
          >
            로그인
          </button>
        </form>
      </div>
    );
  }

  const isScanning = Boolean(status?.worker?.is_scanning);
  const scanProgress =
    isScanning && status?.worker?.total_candidates
      ? Math.min(
          100,
          Math.round(((status.worker.processed_count || 0) / status.worker.total_candidates) * 100)
        )
      : 0;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Sticky Header */}
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/95 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-3 sm:px-6 py-3 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => {
                setActiveTab("gallery");
                setQuery("");
                setDateFrom("");
                setDateTo("");
                setFolder("");
                setLocationFilter("");
                setMediaType("all");
                setSelectedPersonIds([]);
                setActiveContextLabel(null);
                runSearch(1, false, { query: "", person_ids: [] });
              }}
              className="flex items-center gap-2 text-left"
            >
              <div className="w-8 h-8 rounded-lg bg-sky-500/20 border border-sky-500/30 flex items-center justify-center text-sky-400">
                <Sparkles className="w-4 h-4" />
              </div>
              <div>
                <h1 className="text-sm sm:text-base font-semibold leading-tight text-white">
                  NAS AI 사진 검색
                </h1>
                <p className="text-[11px] text-slate-400">
                  {status
                    ? `사진 ${status.db.indexed_images.toLocaleString()} · 동영상 ${status.db.indexed_videos.toLocaleString()} · 인물 ${(status.db.people_count || 0).toLocaleString()}`
                    : "로컬 AI 엔진"}
                </p>
              </div>
            </button>

            {/* Primary Navigation Tabs + Scan Button */}
            <div className="flex items-center gap-1.5 sm:gap-2">
              <nav className="inline-flex rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setActiveTab("gallery")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                    activeTab === "gallery"
                      ? "bg-sky-600 text-white"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  <ImageIcon className="w-3.5 h-3.5" />
                  <span>갤러리</span>
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("people")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                    activeTab === "people"
                      ? "bg-sky-600 text-white"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  <Users className="w-3.5 h-3.5" />
                  <span>인물</span>
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("duplicates")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                    activeTab === "duplicates"
                      ? "bg-sky-600 text-white"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  <Layers className="w-3.5 h-3.5" />
                  <span>중복</span>
                </button>
              </nav>

              <button
                type="button"
                onClick={handleTriggerScan}
                disabled={isScanning || scanningTrigger}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 disabled:opacity-60 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition"
                title="NAS 폴더 신규 파일 스캔 및 AI 분석"
              >
                <RefreshCw
                  className={`w-3.5 h-3.5 ${isScanning ? "animate-spin text-sky-400" : ""}`}
                />
                <span className="hidden sm:inline">
                  {isScanning ? `분석 ${scanProgress}%` : "스캔"}
                </span>
              </button>
            </div>
          </div>

          {/* Search Form (shown in Gallery tab) */}
          {activeTab === "gallery" && (
            <>
              <form onSubmit={handleSearchSubmit} className="flex items-center gap-2">
                <div className="relative flex-1">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    type="text"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder='자연어·글자(OCR)·장소 검색 (예: "바닷가 노을", "영수증", "제주")'
                    className="w-full rounded-xl border border-slate-700/80 bg-slate-900 pl-10 pr-9 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
                  />
                  {query && (
                    <button
                      type="button"
                      onClick={() => setQuery("")}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={loading}
                  className="rounded-xl bg-sky-600 hover:bg-sky-500 disabled:opacity-60 px-4 py-2.5 text-sm font-medium text-white transition shrink-0"
                >
                  검색
                </button>

                <input
                  ref={imageInputRef}
                  type="file"
                  accept="image/*"
                  onChange={handleImageUpload}
                  className="hidden"
                />
                <button
                  type="button"
                  onClick={() => imageInputRef.current?.click()}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-2.5 text-sm text-slate-200 transition shrink-0"
                  title="이미지를 올려 비슷한 사진 찾기"
                >
                  <Upload className="w-4 h-4" />
                  <span className="hidden md:inline">이미지 검색</span>
                </button>

                <button
                  type="button"
                  onClick={() => setShowFilters((v) => !v)}
                  className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2.5 text-sm transition shrink-0 ${
                    showFilters
                      ? "border-sky-500 bg-sky-500/15 text-sky-300"
                      : "border-slate-700 bg-slate-900 hover:bg-slate-800 text-slate-200"
                  }`}
                  title="검색 필터"
                >
                  <SlidersHorizontal className="w-4 h-4" />
                  <span className="hidden md:inline">필터</span>
                </button>
              </form>

              {/* Collapsible Filters */}
              {showFilters && (
                <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-2.5 text-xs">
                  <div>
                    <label className="block text-slate-400 mb-1">검색 모드</label>
                    <select
                      value={mode}
                      onChange={(e) => setMode(e.target.value as SearchMode)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                    >
                      <option value="hybrid">통합 (AI + OCR + 파일명)</option>
                      <option value="semantic">AI 장면 검색만</option>
                      <option value="ocr">사진 속 글자(OCR)만</option>
                      <option value="filename">파일명/폴더/장소만</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1">미디어 유형</label>
                    <select
                      value={mediaType}
                      onChange={(e) => setMediaType(e.target.value as "all" | "image" | "video")}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                    >
                      <option value="all">사진 + 동영상</option>
                      <option value="image">사진만</option>
                      <option value="video">동영상만</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1">시작 날짜</label>
                    <input
                      type="date"
                      value={dateFrom}
                      onChange={(e) => setDateFrom(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1">종료 날짜</label>
                    <input
                      type="date"
                      value={dateTo}
                      onChange={(e) => setDateTo(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1">위치(GPS)</label>
                    <input
                      type="text"
                      value={locationFilter}
                      onChange={(e) => setLocationFilter(e.target.value)}
                      placeholder="예: 서울, 제주, 도쿄"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1">폴더 경로</label>
                    <input
                      type="text"
                      value={folder}
                      onChange={(e) => setFolder(e.target.value)}
                      placeholder="예: 2025/여행"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                    />
                  </div>
                </div>
              )}
            </>
          )}

          {/* Live Scan Progress Banner */}
          {isScanning && status?.worker && (
            <div className="rounded-lg border border-sky-500/30 bg-sky-950/40 px-3 py-2 text-xs text-sky-200 space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate">
                  분석 중 ({status.worker.processed_count || 0} /{" "}
                  {status.worker.total_candidates || 0}):{" "}
                  {status.worker.current_file || "준비 중..."}
                </span>
                <span className="shrink-0 font-mono">{scanProgress}%</span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                <div
                  className="h-full bg-sky-500 transition-all duration-300"
                  style={{ width: `${scanProgress}%` }}
                />
              </div>
            </div>
          )}
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-3 sm:px-6 py-4">
        {error && (
          <div className="mb-4 rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200 flex items-center justify-between gap-2">
            <span>{error}</span>
            <button type="button" onClick={() => setError(null)}>
              <X className="w-4 h-4" />
            </button>
          </div>
        )}

        {/* ==================== TAB 1: GALLERY ==================== */}
        {activeTab === "gallery" && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3 text-xs text-slate-400">
              <div className="flex flex-wrap items-center gap-2">
                {selectedPersonIds.map((pid) => (
                  <span
                    key={pid}
                    className="inline-flex items-center gap-1.5 rounded-full bg-violet-500/15 border border-violet-500/30 px-2.5 py-1 text-violet-200"
                  >
                    <Users className="w-3 h-3" />
                    {getPersonLabel(pid)}
                    <button
                      type="button"
                      onClick={() => handleRemovePersonFilter(pid)}
                      className="hover:text-white"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </span>
                ))}

                {activeContextLabel ? (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-sky-500/15 border border-sky-500/30 px-2.5 py-1 text-sky-300">
                    {activeContextLabel}
                    <button
                      type="button"
                      onClick={() => runSearch(1, false)}
                      className="hover:text-white"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </span>
                ) : (
                  <span>
                    {query.trim()
                      ? `"${query.trim()}" 검색 결과 ${total.toLocaleString()}건`
                      : `전체 미디어 ${total.toLocaleString()}건 (최신 촬영순)`}
                  </span>
                )}
              </div>

              {loading && (
                <span className="inline-flex items-center gap-1.5 text-sky-400">
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  불러오는 중...
                </span>
              )}
            </div>

            {!loading && items.length === 0 && (
              <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 py-20 px-4 text-center space-y-3">
                <ImageIcon className="w-10 h-10 mx-auto text-slate-600" />
                <p className="text-sm text-slate-300 font-medium">
                  {query.trim() || selectedPersonIds.length > 0
                    ? "검색 조건에 맞는 사진이나 동영상이 없습니다."
                    : "아직 인덱싱된 미디어가 없습니다."}
                </p>
                <p className="text-xs text-slate-500">
                  {query.trim()
                    ? "검색 모드를 바꾸거나 필터를 초기화해 보세요."
                    : "우측 상단 '스캔' 버튼 또는 PC 고속 인덱서로 사진 분석을 시작하세요."}
                </p>
              </div>
            )}

            {items.length > 0 && (
              <>
                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-2 sm:gap-3">
                  {items.map((item, idx) => (
                    <button
                      key={`${item.id}-${idx}`}
                      type="button"
                      onClick={() => setSelectedIndex(idx)}
                      className="group relative aspect-square overflow-hidden rounded-xl bg-slate-900 border border-slate-800/80 hover:border-sky-500/60 focus:outline-none transition"
                    >
                      <img
                        src={getThumbUrl(item)}
                        alt={item.file_name}
                        loading="lazy"
                        className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
                      />

                      {item.media_type === "video" && (
                        <span className="absolute top-1.5 right-1.5 inline-flex items-center gap-1 rounded-md bg-black/70 px-1.5 py-0.5 text-[10px] font-medium text-white backdrop-blur-sm">
                          <Film className="w-3 h-3 text-sky-400" />
                          {item.matched_timestamp_sec > 0
                            ? `${formatDuration(item.matched_timestamp_sec)} 일치`
                            : formatDuration(item.duration_sec)}
                        </span>
                      )}

                      {item.ocr_snippet && (
                        <span
                          className="absolute bottom-1.5 right-1.5 rounded-md bg-emerald-600/85 px-1.5 py-0.5 text-[10px] font-medium text-white backdrop-blur-sm inline-flex items-center gap-0.5"
                          title={item.ocr_snippet}
                        >
                          <FileText className="w-2.5 h-2.5" />
                          OCR
                        </span>
                      )}

                      {item.score !== null && (
                        <span className="absolute top-1.5 left-1.5 rounded-md bg-black/65 px-1.5 py-0.5 text-[10px] font-mono text-sky-300 backdrop-blur-sm">
                          {(item.score * 100).toFixed(0)}점
                        </span>
                      )}

                      <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/40 to-transparent p-2 opacity-0 group-hover:opacity-100 transition-opacity text-left">
                        <p className="text-[11px] text-white truncate">{item.file_name}</p>
                        <p className="text-[10px] text-slate-300 truncate">
                          {item.location_text ||
                            (item.taken_at ? item.taken_at.slice(0, 10) : item.folder_path)}
                        </p>
                      </div>
                    </button>
                  ))}
                </div>

                {items.length < total && !activeContextLabel && (
                  <div className="mt-6 flex justify-center">
                    <button
                      type="button"
                      disabled={loading}
                      onClick={() => runSearch(page + 1, true)}
                      className="rounded-xl border border-slate-700 bg-slate-900 hover:bg-slate-800 px-6 py-2.5 text-sm text-slate-200 transition"
                    >
                      더 보기 ({items.length.toLocaleString()} / {total.toLocaleString()})
                    </button>
                  </div>
                )}
              </>
            )}
          </>
        )}

        {/* ==================== TAB 2: PEOPLE ==================== */}
        {activeTab === "people" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-white">
                  인물별 사진 ({people.length}명)
                </h2>
                <p className="text-xs text-slate-400">
                  인물을 클릭하면 해당 인물이 나온 사진으로 필터링합니다. 이름을 붙이거나 같은 인물을 병합할 수 있습니다.
                </p>
              </div>
              <div className="flex items-center gap-2">
                {mergeMode ? (
                  <>
                    <button
                      type="button"
                      disabled={mergeSelectedIds.length < 2}
                      onClick={handleConfirmMerge}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-50 px-3 py-1.5 text-xs font-medium text-white"
                    >
                      <Check className="w-3.5 h-3.5" />
                      선택한 {mergeSelectedIds.length}명 병합
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setMergeMode(false);
                        setMergeSelectedIds([]);
                      }}
                      className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
                    >
                      취소
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={() => setMergeMode(true)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-200"
                    >
                      <Merge className="w-3.5 h-3.5" />
                      인물 병합
                    </button>
                    <button
                      type="button"
                      disabled={clusteringBusy}
                      onClick={handleClusterNow}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 disabled:opacity-60 px-3 py-1.5 text-xs text-slate-200"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${clusteringBusy ? "animate-spin" : ""}`} />
                      미분류 얼굴 재그룹화
                    </button>
                  </>
                )}
              </div>
            </div>

            {peopleLoading ? (
              <div className="py-16 flex justify-center text-slate-400">
                <Loader2 className="w-6 h-6 animate-spin" />
              </div>
            ) : people.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 py-16 text-center space-y-2">
                <Users className="w-9 h-9 mx-auto text-slate-600" />
                <p className="text-sm text-slate-300">아직 그룹화된 인물이 없습니다.</p>
                <p className="text-xs text-slate-500">
                  사진 분석(2장 이상 등장하는 동일 인물)이 완료되면 자동으로 인물 그룹이 생성됩니다.
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
                {people.map((person) => {
                  const isMergeSelected = mergeSelectedIds.includes(person.id);
                  return (
                    <div
                      key={person.id}
                      className={`rounded-2xl border p-3 bg-slate-900/60 flex flex-col items-center gap-2 transition ${
                        isMergeSelected
                          ? "border-sky-500 ring-2 ring-sky-500/30"
                          : "border-slate-800 hover:border-slate-700"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => {
                          if (mergeMode) {
                            setMergeSelectedIds((prev) =>
                              prev.includes(person.id)
                                ? prev.filter((id) => id !== person.id)
                                : [...prev, person.id]
                            );
                          } else {
                            handleFilterByPerson(person.id);
                          }
                        }}
                        className="relative w-24 h-24 rounded-full overflow-hidden bg-slate-800 border-2 border-slate-700 hover:border-sky-500 transition"
                      >
                        {person.cover_face_thumb ? (
                          <img
                            src={getFaceThumbUrl(person.cover_face_thumb)}
                            alt={person.name || `인물 ${person.id}`}
                            className="w-full h-full object-cover"
                          />
                        ) : (
                          <Users className="w-8 h-8 m-auto text-slate-500" />
                        )}
                      </button>

                      {editingPersonId === person.id ? (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            handleSavePersonName(person.id);
                          }}
                          className="w-full flex items-center gap-1"
                        >
                          <input
                            type="text"
                            value={editingName}
                            onChange={(e) => setEditingName(e.target.value)}
                            placeholder="이름 입력"
                            className="w-full rounded-md border border-slate-600 bg-slate-950 px-2 py-1 text-xs text-white"
                            autoFocus
                          />
                          <button
                            type="submit"
                            className="rounded-md bg-sky-600 p-1 text-white"
                            title="저장"
                          >
                            <Check className="w-3.5 h-3.5" />
                          </button>
                        </form>
                      ) : (
                        <div className="w-full text-center">
                          <p className="text-sm font-medium text-white truncate">
                            {person.name || `인물 #${person.id}`}
                          </p>
                          <p className="text-[11px] text-slate-400">
                            사진 {person.photo_count.toLocaleString()}장
                          </p>
                          {!mergeMode && (
                            <div className="mt-1.5 flex items-center justify-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  setEditingPersonId(person.id);
                                  setEditingName(person.name || "");
                                }}
                                className="rounded-md border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:text-white inline-flex items-center gap-1"
                              >
                                <Pencil className="w-3 h-3" /> 이름
                              </button>
                              <button
                                type="button"
                                onClick={() => handleHidePerson(person.id)}
                                className="rounded-md border border-slate-700 px-2 py-0.5 text-[11px] text-slate-400 hover:text-rose-300 inline-flex items-center gap-1"
                                title="목록에서 숨기기"
                              >
                                <EyeOff className="w-3 h-3" />
                              </button>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* ==================== TAB 3: DUPLICATES ==================== */}
        {activeTab === "duplicates" && (
          <div className="space-y-6">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold text-white">중복 / 유사 사진 목록</h2>
                <p className="text-xs text-slate-400">
                  원본 폴더는 읽기 전용으로 보호됩니다. 경로를 복사해 시놀로지 File Station이나 Synology Photos에서 안전하게 정리하세요.
                </p>
              </div>
              <button
                type="button"
                onClick={refreshDuplicates}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-200"
              >
                <RefreshCw className="w-3.5 h-3.5" /> 새로고침
              </button>
            </div>

            {duplicatesLoading ? (
              <div className="py-16 flex justify-center text-slate-400">
                <Loader2 className="w-6 h-6 animate-spin" />
              </div>
            ) : !duplicates ||
              (duplicates.exact_groups.length === 0 && duplicates.similar_groups.length === 0) ? (
              <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 py-16 text-center space-y-2">
                <Layers className="w-9 h-9 mx-auto text-slate-600" />
                <p className="text-sm text-slate-300">발견된 중복 사진이 없습니다.</p>
              </div>
            ) : (
              <>
                {duplicates.exact_groups.length > 0 && (
                  <section className="space-y-3">
                    <h3 className="text-sm font-semibold text-amber-300">
                      완전 동일 파일 ({duplicates.exact_groups.length}개 그룹 · 절약 가능 용량{" "}
                      {formatBytes(
                        duplicates.exact_groups.reduce((acc, g) => acc + g.wasted_bytes, 0)
                      )}
                      )
                    </h3>
                    {duplicates.exact_groups.map((grp) => (
                      <div
                        key={`exact-${grp.group_key}`}
                        className="rounded-xl border border-slate-800 bg-slate-900/60 p-3 space-y-2"
                      >
                        <div className="flex items-center justify-between text-xs text-slate-400">
                          <span>동일 파일 {grp.items.length}개</span>
                          <span className="text-amber-300">
                            중복 용량: {formatBytes(grp.wasted_bytes)}
                          </span>
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                          {grp.items.map((f) => (
                            <div
                              key={f.id}
                              className="flex items-center gap-3 rounded-lg border border-slate-800 bg-slate-950/70 p-2"
                            >
                              <img
                                src={getThumbUrl(f)}
                                alt={f.file_name}
                                className="w-14 h-14 rounded-lg object-cover shrink-0"
                              />
                              <div className="min-w-0 flex-1 text-xs">
                                <p className="font-medium text-white truncate">{f.file_name}</p>
                                <p className="text-[11px] text-slate-400 truncate" title={f.rel_path}>
                                  {f.rel_path}
                                </p>
                                <p className="text-[10px] text-slate-500">
                                  {formatBytes(f.file_size)} ·{" "}
                                  {f.width && f.height ? `${f.width}×${f.height}` : "-"}
                                </p>
                              </div>
                              <button
                                type="button"
                                onClick={() => copyText(f.rel_path, "path")}
                                className="rounded-md border border-slate-700 p-1.5 text-slate-300 hover:text-white shrink-0"
                                title="경로 복사"
                              >
                                <Copy className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          ))}
                        </div>
                      </div>
                    ))}
                  </section>
                )}

                {duplicates.similar_groups.length > 0 && (
                  <section className="space-y-3">
                    <h3 className="text-sm font-semibold text-sky-300">
                      시각적 유사/리사이즈 중복 ({duplicates.similar_groups.length}개 그룹)
                    </h3>
                    {duplicates.similar_groups.map((grp) => (
                      <div
                        key={`sim-${grp.group_key}`}
                        className="rounded-xl border border-slate-800 bg-slate-900/60 p-3 space-y-2"
                      >
                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                          {grp.items.map((f) => (
                            <div
                              key={f.id}
                              className="flex items-center gap-3 rounded-lg border border-slate-800 bg-slate-950/70 p-2"
                            >
                              <img
                                src={getThumbUrl(f)}
                                alt={f.file_name}
                                className="w-14 h-14 rounded-lg object-cover shrink-0"
                              />
                              <div className="min-w-0 flex-1 text-xs">
                                <p className="font-medium text-white truncate">{f.file_name}</p>
                                <p className="text-[11px] text-slate-400 truncate" title={f.rel_path}>
                                  {f.rel_path}
                                </p>
                                <p className="text-[10px] text-slate-500">
                                  {formatBytes(f.file_size)} ·{" "}
                                  {f.width && f.height ? `${f.width}×${f.height}` : "-"}
                                </p>
                              </div>
                              <button
                                type="button"
                                onClick={() => copyText(f.rel_path, "path")}
                                className="rounded-md border border-slate-700 p-1.5 text-slate-300 hover:text-white shrink-0"
                                title="경로 복사"
                              >
                                <Copy className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          ))}
                        </div>
                      </div>
                    ))}
                  </section>
                )}
              </>
            )}
          </div>
        )}
      </main>

      {/* Lightbox Detail Modal */}
      {selectedItem && (
        <div
          className="fixed inset-0 z-50 bg-black/90 backdrop-blur-sm flex flex-col lg:flex-row"
          onClick={() => setSelectedIndex(null)}
        >
          <div
            className="relative flex-1 flex items-center justify-center p-3 sm:p-6 min-h-0"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => setSelectedIndex(null)}
              className="absolute top-3 right-3 z-10 rounded-full bg-black/60 hover:bg-black p-2 text-slate-200"
              aria-label="닫기"
            >
              <X className="w-5 h-5" />
            </button>

            {selectedIndex !== null && selectedIndex > 0 && (
              <button
                type="button"
                onClick={() => setSelectedIndex(selectedIndex - 1)}
                className="absolute left-3 top-1/2 -translate-y-1/2 z-10 rounded-full bg-black/60 hover:bg-black p-2.5 text-white"
              >
                <ChevronLeft className="w-5 h-5" />
              </button>
            )}

            {selectedIndex !== null && selectedIndex < items.length - 1 && (
              <button
                type="button"
                onClick={() => setSelectedIndex(selectedIndex + 1)}
                className="absolute right-3 top-1/2 -translate-y-1/2 z-10 rounded-full bg-black/60 hover:bg-black p-2.5 text-white"
              >
                <ChevronRight className="w-5 h-5" />
              </button>
            )}

            {selectedItem.media_type === "video" ? (
              <video
                key={selectedItem.id}
                ref={videoRef}
                src={getStreamUrl(selectedItem.id)}
                controls
                autoPlay
                playsInline
                onLoadedMetadata={() => {
                  if (videoRef.current && selectedItem.matched_timestamp_sec > 0) {
                    videoRef.current.currentTime = selectedItem.matched_timestamp_sec;
                  }
                }}
                className="max-h-[70vh] lg:max-h-[90vh] max-w-full rounded-xl bg-black shadow-2xl"
              />
            ) : (
              <img
                src={getPreviewUrl(selectedItem.id)}
                alt={selectedItem.file_name}
                className="max-h-[70vh] lg:max-h-[90vh] max-w-full object-contain rounded-xl shadow-2xl"
              />
            )}
          </div>

          <aside
            className="w-full lg:w-80 xl:w-96 border-t lg:border-t-0 lg:border-l border-slate-800 bg-slate-950 p-4 sm:p-5 overflow-y-auto max-h-[38vh] lg:max-h-screen space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div>
              <h2 className="text-sm font-semibold text-white break-all">
                {selectedItem.file_name}
              </h2>
              <p className="text-xs text-slate-400 break-all mt-0.5">
                {selectedItem.rel_path}
              </p>
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => handleFindSimilar(selectedItem)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 px-3 py-1.5 text-xs font-medium text-white transition"
              >
                <Sparkles className="w-3.5 h-3.5" />
                비슷한 사진
              </button>
              <a
                href={getStreamUrl(selectedItem.id, true)}
                download={selectedItem.file_name}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-200 transition"
              >
                <Download className="w-3.5 h-3.5" />
                다운로드
              </a>
              <button
                type="button"
                onClick={() => copyText(selectedItem.rel_path, "path")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-200 transition"
              >
                <Copy className="w-3.5 h-3.5" />
                {copiedPath ? "복사됨!" : "경로 복사"}
              </button>
            </div>

            <dl className="space-y-2 text-xs border-t border-slate-800 pt-3">
              <div className="flex justify-between gap-2">
                <dt className="text-slate-400">촬영 일시</dt>
                <dd className="text-slate-200">{formatDate(selectedItem.taken_at)}</dd>
              </div>
              {(detail?.location_text || selectedItem.location_text) && (
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400 inline-flex items-center gap-1">
                    <MapPin className="w-3 h-3" /> 위치
                  </dt>
                  <dd className="text-slate-200 text-right">
                    {detail?.location_text || selectedItem.location_text}
                  </dd>
                </div>
              )}
              <div className="flex justify-between gap-2">
                <dt className="text-slate-400">해상도</dt>
                <dd className="text-slate-200">
                  {selectedItem.width && selectedItem.height
                    ? `${selectedItem.width} × ${selectedItem.height}`
                    : "-"}
                </dd>
              </div>
              {detail?.file_size && (
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">파일 크기</dt>
                  <dd className="text-slate-200">{formatBytes(detail.file_size)}</dd>
                </div>
              )}
              {selectedItem.camera_model && (
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400 inline-flex items-center gap-1">
                    <Camera className="w-3 h-3" /> 카메라
                  </dt>
                  <dd className="text-slate-200 text-right">{selectedItem.camera_model}</dd>
                </div>
              )}
              {selectedItem.media_type === "video" && (
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">동영상 길이</dt>
                  <dd className="text-slate-200">{formatDuration(selectedItem.duration_sec)}</dd>
                </div>
              )}
            </dl>

            {/* Detected Faces in Photo */}
            {detail?.faces && detail.faces.length > 0 && (
              <div className="border-t border-slate-800 pt-3 space-y-2">
                <p className="text-xs font-medium text-slate-300">인식된 인물</p>
                <div className="flex flex-wrap gap-2">
                  {detail.faces.map((fc) => (
                    <button
                      key={fc.face_id}
                      type="button"
                      disabled={fc.person_id === null}
                      onClick={() => {
                        if (fc.person_id !== null) handleFilterByPerson(fc.person_id);
                      }}
                      className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-900 hover:border-sky-500 disabled:opacity-60 pl-1 pr-2.5 py-0.5 text-xs text-slate-200"
                    >
                      {fc.face_thumb && (
                        <img
                          src={getFaceThumbUrl(fc.face_thumb)}
                          alt=""
                          className="w-6 h-6 rounded-full object-cover"
                        />
                      )}
                      <span>
                        {fc.person_name || (fc.person_id ? `인물 #${fc.person_id}` : "미분류")}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* OCR Extracted Text */}
            {detail?.ocr_text && (
              <div className="border-t border-slate-800 pt-3 space-y-1.5">
                <div className="flex items-center justify-between">
                  <p className="text-xs font-medium text-slate-300">추출된 텍스트 (OCR)</p>
                  <button
                    type="button"
                    onClick={() => copyText(detail.ocr_text, "ocr")}
                    className="text-[11px] text-sky-400 hover:text-sky-300 inline-flex items-center gap-1"
                  >
                    <Copy className="w-3 h-3" />
                    {copiedOcr ? "복사됨!" : "텍스트 복사"}
                  </button>
                </div>
                <p className="text-xs text-slate-300 whitespace-pre-wrap rounded-lg bg-slate-900 p-2.5 border border-slate-800 max-h-48 overflow-y-auto">
                  {detail.ocr_text}
                </p>
              </div>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
