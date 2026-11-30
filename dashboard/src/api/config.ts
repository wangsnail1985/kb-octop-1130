/** API base helpers for kb-octop-1130 (same-origin /api). */

export function getApiUrl(path: string): string {
  const apiPrefix = "/api";
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${apiPrefix}${normalizedPath}`;
}

export function getWsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss://" : "ws://";
  return `${proto}${window.location.host}/api${path.startsWith("/") ? path : `/${path}`}`;
}
