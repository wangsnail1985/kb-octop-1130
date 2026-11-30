/** Minimal typed fetch layer for kb-octop-1130 (JWT bearer, /api base). */

const AUTH_TOKEN_KEY = "kb_auth_token";

export const UNAUTHORIZED_EVENT = "kb:unauthorized";

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

export function getApiUrl(path: string): string {
  if (path.startsWith("/api/") || path === "/api") return path;
  return `/api${path.startsWith("/") ? path : `/${path}`}`;
}

export function setAuthToken(token: string): void {
  localStorage.setItem(AUTH_TOKEN_KEY, token);
}

export function getAuthToken(): string {
  return localStorage.getItem(AUTH_TOKEN_KEY) || "";
}

export function clearAuthToken(): void {
  localStorage.removeItem(AUTH_TOKEN_KEY);
}

function authHeaders(extra?: HeadersInit): HeadersInit {
  const token = getAuthToken();
  const headers: Record<string, string> = {
    "Accept-Language": navigator.language?.toLowerCase().startsWith("zh") ? "zh" : "en",
    ...(extra as Record<string, string> | undefined),
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

async function parseEnvelope(response: Response): Promise<never> {
  let code = "INTERNAL_ERROR";
  let message = response.statusText || "Request failed";
  try {
    const body = (await response.json()) as { error?: { code?: string; message?: string } };
    if (body?.error?.code) code = body.error.code;
    if (body?.error?.message) message = body.error.message;
  } catch {
    // keep defaults
  }
  if (response.status === 401) {
    clearAuthToken();
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  throw new ApiError(code, message, response.status);
}

async function handle<T>(response: Response): Promise<T> {
  if (!response.ok) {
    await parseEnvelope(response);
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  if (!text) return undefined as T;
  return JSON.parse(text) as T;
}

export async function request<T>(
  path: string,
  init: RequestInit & { headers?: HeadersInit } = {},
): Promise<T> {
  const response = await fetch(getApiUrl(path), {
    ...init,
    headers: authHeaders({
      "Content-Type": "application/json",
      ...(init.headers as Record<string, string> | undefined),
    }),
  });
  return handle<T>(response);
}

export async function requestBlob(
  path: string,
  init: RequestInit & { headers?: HeadersInit } = {},
  onProgress?: (loaded: number, total: number) => void,
): Promise<Blob> {
  const headers = authHeaders((init.headers as Record<string, string> | undefined) || {});
  const response = await fetch(getApiUrl(path), { ...init, headers });
  if (!response.ok) await parseEnvelope(response);
  const total = Number(response.headers.get("content-length") || 0);
  if (!response.body || !onProgress) return response.blob();
  const reader = response.body.getReader();
  const chunks: BlobPart[] = [];
  let loaded = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value) {
      chunks.push(value as unknown as BlobPart);
      loaded += value.byteLength;
      onProgress(loaded, total);
    }
  }
  return new Blob(chunks);
}

/** POST/PUT multipart upload; extra fields via FormData. */
export async function requestUpload<T>(
  path: string,
  file: File | Blob | FormData,
  options: {
    field?: string;
    filename?: string;
    fields?: Record<string, string>;
    method?: string;
  } = {},
  onProgress?: (percent: number) => void,
): Promise<T> {
  let form: FormData;
  if (file instanceof FormData) {
    form = file;
  } else {
    form = new FormData();
    form.append(
      options.field || "upload",
      file,
      options.filename || (file as File).name || "file",
    );
    for (const [key, value] of Object.entries(options.fields || {})) {
      form.append(key, value);
    }
  }
  void onProgress;
  const token = getAuthToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(getApiUrl(path), {
    method: options.method || "POST",
    headers,
    body: form,
  });
  return handle<T>(response);
}

/** Legacy helper kept so ported modules compile; the standalone service has no bridge. */
export function bridgeAgentHeaders(_agentId?: string | null): Record<string, string> {
  return {};
}
