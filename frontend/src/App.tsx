import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Camera,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  Film,
  Image as ImageIcon,
  Loader2,
  Lock,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import {
  getAuthMe,
  getIndexerStatus,
  getMediaDetail,
  getPreviewUrl,
  getStreamUrl,
  getThumbUrl,
  IndexerStatusResponse,
  login,
  MediaDetail,
  MediaItem,
  searchByImage,
  searchMedia,
  searchSimilar,
  triggerScan,
} from "./api";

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
  // Auth state
  const [authChecked, setAuthChecked] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [passwordInput, setPasswordInput] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);

  // Search & Filter state
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"hybrid" | "semantic" | "filename">("hybrid");
  const [mediaType, setMediaType] = useState<"all" | "image" | "video">("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [folder, setFolder] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [activeContextLabel, setActiveContextLabel] = useState<string | null>(null);

  // Results state
  const [items, setItems] = useState<MediaItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Indexer status
  const [status, setStatus] = useState<IndexerStatusResponse | null>(null);
  const [scanningTrigger, setScanningTrigger] = useState(false);

  // Lightbox state
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const [detail, setDetail] = useState<MediaDetail | null>(null);
  const [copiedPath, setCopiedPath] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const imageInputRef = useRef<HTMLInputElement | null>(null);

  const pageSize = 60;

  // Check authentication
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
      // ignore transient errors
    }
  }, []);

  const runSearch = useCallback(
    async (targetPage = 1, append = false) => {
      setLoading(true);
      setError(null);
      if (!append) setActiveContextLabel(null);
      try {
        const res = await searchMedia({
          query,
          mode,
          media_type: mediaType,
          date_from: dateFrom || undefined,
          date_to: dateTo || undefined,
          folder: folder || undefined,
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
    [query, mode, mediaType, dateFrom, dateTo, folder]
  );

  // Initial load after auth
  useEffect(() => {
    if (!authChecked || !authenticated) return;
    runSearch(1, false);
    refreshStatus();
  }, [authChecked, authenticated]); // eslint-disable-line react-hooks/exhaustive-deps

  // Poll indexer status faster while scanning
  useEffect(() => {
    if (!authenticated) return;
    const interval = status?.worker?.is_scanning ? 3000 : 15000;
    const timer = window.setInterval(() => {
      refreshStatus();
    }, interval);
    return () => window.clearInterval(timer);
  }, [authenticated, status?.worker?.is_scanning, refreshStatus]);

  // Fetch full media detail when Lightbox opens
  const selectedItem = selectedIndex !== null ? items[selectedIndex] ?? null : null;
  useEffect(() => {
    if (!selectedItem) {
      setDetail(null);
      return;
    }
    setCopiedPath(false);
    getMediaDetail(selectedItem.id)
      .then(setDetail)
      .catch(() => setDetail(null));
  }, [selectedItem]);

  // Keyboard navigation in Lightbox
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
    runSearch(1, false);
  };

  const handleImageUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    e.target.value = "";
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

  const handleCopyPath = async (relPath: string) => {
    try {
      await navigator.clipboard.writeText(relPath);
      setCopiedPath(true);
      setTimeout(() => setCopiedPath(false), 1800);
    } catch {
      // clipboard unsupported on non-HTTPS LAN origins
    }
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
      {/* Top Sticky Header */}
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/90 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-3 sm:px-6 py-3 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setDateFrom("");
                setDateTo("");
                setFolder("");
                setMediaType("all");
                setActiveContextLabel(null);
                setTimeout(() => runSearch(1, false), 0);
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
                    ? `사진 ${status.db.indexed_images.toLocaleString()}장 · 동영상 ${status.db.indexed_videos.toLocaleString()}개`
                    : "로컬 SigLIP 2 엔진"}
                </p>
              </div>
            </button>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleTriggerScan}
                disabled={isScanning || scanningTrigger}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 disabled:opacity-60 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition"
                title="NAS 폴더 신규 파일 스캔 및 AI 분석"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${isScanning ? "animate-spin text-sky-400" : ""}`} />
                <span>{isScanning ? `분석 중 ${scanProgress}%` : "스캔"}</span>
              </button>
            </div>
          </div>

          {/* Search Form */}
          <form onSubmit={handleSearchSubmit} className="flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder='자연어로 검색해 보세요 (예: "바닷가 노을", "웃는 강아지", "눈 오는 날")'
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
              <span className="hidden sm:inline">이미지 검색</span>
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
              <span className="hidden sm:inline">필터</span>
            </button>
          </form>

          {/* Collapsible Filters */}
          {showFilters && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5 text-xs">
              <div>
                <label className="block text-slate-400 mb-1">검색 모드</label>
                <select
                  value={mode}
                  onChange={(e) => setMode(e.target.value as "hybrid" | "semantic" | "filename")}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                >
                  <option value="hybrid">통합 (AI 장면 + 파일명)</option>
                  <option value="semantic">AI 장면 검색만</option>
                  <option value="filename">파일명/폴더명만</option>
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
                <label className="block text-slate-400 mb-1">폴더 경로 포함</label>
                <input
                  type="text"
                  value={folder}
                  onChange={(e) => setFolder(e.target.value)}
                  placeholder="예: 2025/제주도"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                />
              </div>
            </div>
          )}

          {/* Live Scan Progress Banner */}
          {isScanning && status?.worker && (
            <div className="rounded-lg border border-sky-500/30 bg-sky-950/40 px-3 py-2 text-xs text-sky-200 space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate">
                  분석 중 ({status.worker.processed_count || 0} / {status.worker.total_candidates || 0}
                  ): {status.worker.current_file || "준비 중..."}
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
        {/* Status / Active Context Row */}
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3 text-xs text-slate-400">
          <div className="flex items-center gap-2">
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

        {error && (
          <div className="mb-4 rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200">
            {error}
          </div>
        )}

        {/* Empty State */}
        {!loading && items.length === 0 && (
          <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 py-20 px-4 text-center space-y-3">
            <ImageIcon className="w-10 h-10 mx-auto text-slate-600" />
            <p className="text-sm text-slate-300 font-medium">
              {query.trim()
                ? "검색 조건에 맞는 사진이나 동영상이 없습니다."
                : "아직 인덱싱된 미디어가 없습니다."}
            </p>
            <p className="text-xs text-slate-500">
              {query.trim()
                ? "검색어를 조금 다르게 입력하거나 필터를 초기화해 보세요."
                : "우측 상단의 '스캔' 버튼을 누르면 NAS 사진 폴더를 읽기 전용으로 분석합니다."}
            </p>
          </div>
        )}

        {/* Responsive Gallery Grid */}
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

                  {/* Video badge */}
                  {item.media_type === "video" && (
                    <span className="absolute top-1.5 right-1.5 inline-flex items-center gap-1 rounded-md bg-black/70 px-1.5 py-0.5 text-[10px] font-medium text-white backdrop-blur-sm">
                      <Film className="w-3 h-3 text-sky-400" />
                      {item.matched_timestamp_sec > 0
                        ? `${formatDuration(item.matched_timestamp_sec)} 일치`
                        : formatDuration(item.duration_sec)}
                    </span>
                  )}

                  {/* Similarity score pill */}
                  {item.score !== null && (
                    <span className="absolute top-1.5 left-1.5 rounded-md bg-black/65 px-1.5 py-0.5 text-[10px] font-mono text-sky-300 backdrop-blur-sm">
                      {(item.score * 100).toFixed(0)}점
                    </span>
                  )}

                  {/* Hover Footer */}
                  <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/40 to-transparent p-2 opacity-0 group-hover:opacity-100 transition-opacity text-left">
                    <p className="text-[11px] text-white truncate">{item.file_name}</p>
                    <p className="text-[10px] text-slate-300 truncate">
                      {item.taken_at ? item.taken_at.slice(0, 10) : item.folder_path}
                    </p>
                  </div>
                </button>
              ))}
            </div>

            {/* Load More */}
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
      </main>

      {/* Lightbox Detail Modal */}
      {selectedItem && (
        <div
          className="fixed inset-0 z-50 bg-black/90 backdrop-blur-sm flex flex-col lg:flex-row"
          onClick={() => setSelectedIndex(null)}
        >
          {/* Media Stage */}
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

          {/* Info Sidebar */}
          <aside
            className="w-full lg:w-80 xl:w-96 border-t lg:border-t-0 lg:border-l border-slate-800 bg-slate-950 p-4 sm:p-5 overflow-y-auto max-h-[35vh] lg:max-h-screen space-y-4"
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
                비슷한 사진 찾기
              </button>
              <a
                href={getStreamUrl(selectedItem.id, true)}
                download={selectedItem.file_name}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-200 transition"
              >
                <Download className="w-3.5 h-3.5" />
                원본 다운로드
              </a>
              <button
                type="button"
                onClick={() => handleCopyPath(selectedItem.rel_path)}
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
              {detail?.gps_lat != null && detail?.gps_lon != null && (
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">GPS 좌표</dt>
                  <dd className="text-slate-200 font-mono">
                    {detail.gps_lat.toFixed(5)}, {detail.gps_lon.toFixed(5)}
                  </dd>
                </div>
              )}
            </dl>

            {detail?.ocr_text && (
              <div className="border-t border-slate-800 pt-3 space-y-1.5">
                <p className="text-xs font-medium text-slate-300">추출된 텍스트 (OCR)</p>
                <p className="text-xs text-slate-400 whitespace-pre-wrap rounded-lg bg-slate-900 p-2.5 border border-slate-800">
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
