/**
 * Resolve any stored photo value (data URI, /api/ URL, http(s) URL, blob URL, or raw base64)
 * into a browser-safe <img src> string.
 */
export function resolveImgSrc(val) {
  if (!val || typeof val !== 'string') return '';
  if (
    val.startsWith('data:') ||
    val.startsWith('/api/') ||
    val.startsWith('http://') ||
    val.startsWith('https://') ||
    val.startsWith('blob:')
  ) {
    return val;
  }
  return `data:image/jpeg;base64,${val}`;
}
