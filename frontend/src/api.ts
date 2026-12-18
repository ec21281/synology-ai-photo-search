export interface MediaItem {
  id: number;
  rel_path: string;
  file_name: string;
  folder_path: string;
  media_type: "image" | "video";
  width: number | null;
  height: number | null;
  duration_sec: number | null;
  taken_at: string | null;
  location_text: string | null;
  camera_model: string | null;
  thumb_path: string | null;
  matched_timestamp_sec: number;
  score: number | null;
  ocr_snippet?: string | null;
}

export interface MediaFace {
  face_id: number;
  person_id: number | null;
  face_thumb: string | null;
  person_name: string | null;
}

export interface MediaDetail extends MediaItem {
  file_size: number;
  sha256: string | null;
  phash: string | null;
  gps_lat: number | null;
  gps_lon: number | null;
  ocr_text: string;
  faces: MediaFace[];
  frames: Array<{
    id: number;
    frame_index: number;
    timestamp_sec: number;
    frame_thumb: string | null;
  }>;
}

export interface PersonItem {
  id: number;
  name: string | null;
  is_hidden: boolean;
  photo_count: number;
  cover_face_thumb: string | null;
}

export interface DuplicateFile {
  id: number;
  rel_path: string;
  file_name: string;
  folder_path: string;
  media_type: "image" | "video";
  file_size: number;
  width: number | null;
  height: number | null;
  taken_at: string | null;
  thumb_path: string | null;
}

export interface DuplicateGroup {
  group_key: string;
  kind: "exact" | "similar";
  wasted_bytes: number;
  items: DuplicateFile[];
}

export interface DuplicatesResponse {
  exact_groups: DuplicateGroup[];
  similar_groups: DuplicateGroup[];
}

export interface SearchResponse {
  total: number;
  page: number;
  page_size: number;
  items: MediaItem[];
}

export interface IndexerStatusResponse {
  db: {
    indexed_images: number;
    indexed_videos: number;
    error_files: number;
    pending_files: number;
    ocr_entries?: number;
    people_count?: number;
  };
  worker: {
    is_scanning: boolean;
    current_file?: string | null;
    total_candidates?: number;
    processed_count?: number;
    indexed_count?: number;
    skipped_count?: number;
    failed_count?: number;
    last_scan_finished_at?: string | null;
    model_version?: string;
    vision_model_loaded?: boolean;
    text_model_loaded?: boolean;
    ocr_model_loaded?: boolean;
    face_model_loaded?: boolean;
    error?: string;
  };
}

export interface SearchParams {
  query: string;
  mode: "hybrid" | "semantic" | "ocr" | "filename";
  media_type: "all" | "image" | "video";
  date_from?: string;
  date_to?: string;
  folder?: string;
  location?: string;
  person_ids?: number[];
  page: number;
  page_size: number;
}

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `요청 오류 (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export async function getAuthMe(): Promise<{ auth_enabled: boolean; authenticated: boolean }> {
  const res = await fetch("/api/auth/me", { credentials: "same-origin" });
  return handleJson(res);
}

export async function login(password: string): Promise<void> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({ password }),
  });
  await handleJson(res);
}

export async function searchMedia(params: SearchParams): Promise<SearchResponse> {
  const res = await fetch("/api/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({
      ...params,
      date_from: params.date_from || null,
      date_to: params.date_to || null,
      folder: params.folder || null,
      location: params.location || null,
      person_ids: params.person_ids || [],
    }),
  });
  return handleJson(res);
}

export async function searchByImage(file: File): Promise<SearchResponse> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch("/api/search/by-image", {
    method: "POST",
    credentials: "same-origin",
    body: form,
  });
  return handleJson(res);
}

export async function searchSimilar(mediaId: number): Promise<SearchResponse> {
  const res = await fetch(`/api/media/${mediaId}/similar`, {
    credentials: "same-origin",
  });
  return handleJson(res);
}

export async function getMediaDetail(mediaId: number): Promise<MediaDetail> {
  const res = await fetch(`/api/media/${mediaId}`, {
    credentials: "same-origin",
  });
  return handleJson(res);
}

export async function listPeople(): Promise<{ items: PersonItem[] }> {
  const res = await fetch("/api/people", { credentials: "same-origin" });
  return handleJson(res);
}

export async function updatePerson(
  personId: number,
  body: { name?: string; is_hidden?: boolean }
): Promise<void> {
  const res = await fetch(`/api/people/${personId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify(body),
  });
  await handleJson(res);
}

export async function mergePeople(targetId: number, sourceIds: number[]): Promise<void> {
  const res = await fetch("/api/people/merge", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({ target_id: targetId, source_ids: sourceIds }),
  });
  await handleJson(res);
}

export async function clusterPeople(): Promise<void> {
  const res = await fetch("/api/people/cluster", {
    method: "POST",
    credentials: "same-origin",
  });
  await handleJson(res);
}

export async function getDuplicates(): Promise<DuplicatesResponse> {
  const res = await fetch("/api/duplicates", { credentials: "same-origin" });
  return handleJson(res);
}

export async function getIndexerStatus(): Promise<IndexerStatusResponse> {
  const res = await fetch("/api/indexer/status", {
    credentials: "same-origin",
  });
  return handleJson(res);
}

export async function triggerScan(): Promise<void> {
  const res = await fetch("/api/indexer/scan", {
    method: "POST",
    credentials: "same-origin",
  });
  await handleJson(res);
}

export function getThumbUrl(item: { id: number; thumb_path: string | null }): string {
  const q = item.thumb_path ? `?thumb=${encodeURIComponent(item.thumb_path)}` : "";
  return `/api/media/${item.id}/thumbnail${q}`;
}

export function getFaceThumbUrl(relThumb: string | null): string {
  if (!relThumb) return "";
  return `/api/faces/thumb/${relThumb}`;
}

export function getPreviewUrl(id: number): string {
  return `/api/media/${id}/preview`;
}

export function getStreamUrl(id: number, download = false): string {
  return `/api/media/${id}/stream${download ? "?download=true" : ""}`;
}
