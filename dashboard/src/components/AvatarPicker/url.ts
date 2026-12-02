/** True when ``url`` points at an uploaded avatar API resource. */
export function isUploadedAvatarUrl(url?: string | null): boolean {
  const text = (url || "").trim().split("?")[0];
  if (!text) return false;
  return /\/avatar\/?$/.test(text);
}
