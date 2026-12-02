/**
 * Media URL helpers shared by the avatar/image loaders.
 *
 * Only authenticated-resource detection and image MIME normalisation are
 * needed here: the app renders knowledge-base avatars and markdown images.
 */

export function isDataUrl(url: string): boolean {
  return url.startsWith("data:");
}

/** True for same-origin API URLs that require an Authorization header. */
export function needsAuthBlobFetch(url: string): boolean {
  const path = url.startsWith("http") ? new URL(url).pathname : url.split("?")[0];
  if (/^\/api\/knowledge-bases\/[^/]+\/avatar$/.test(path)) return true;
  return false;
}

export function guessImageMime(
  filename?: string,
  fallback = "image/png",
): string {
  const ext = (filename || "").split(".").pop()?.toLowerCase();
  if (ext === "jpg" || ext === "jpeg") return "image/jpeg";
  if (ext === "gif") return "image/gif";
  if (ext === "webp") return "image/webp";
  if (ext === "svg") return "image/svg+xml";
  if (ext === "bmp") return "image/bmp";
  return fallback;
}

export function asImageBlob(blob: Blob, filename?: string): Blob {
  if (blob.type && blob.type !== "application/octet-stream") return blob;
  return new Blob([blob], { type: guessImageMime(filename) });
}
