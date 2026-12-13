/** Zdjęcia profilu reportera: walidacja po stronie przeglądarki i kodowanie base64 do API. */

export const MIN_PHOTOS = 3
export const MAX_PHOTOS = 10
export const MAX_PHOTO_BYTES = 5 * 1024 * 1024
export const PHOTO_TYPES = ['image/jpeg', 'image/png']

/** Powód odrzucenia zdjęcia albo ``null``. Ostateczną ocenę (czy jest twarz) robi backend. */
export function photoProblem(file: File): string | null {
  if (!PHOTO_TYPES.includes(file.type)) return `${file.name}: dozwolone są tylko zdjęcia JPEG i PNG.`
  if (file.size > MAX_PHOTO_BYTES) return `${file.name}: zdjęcie jest większe niż 5 MB.`
  return null
}

export async function toBase64(file: Blob): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let binary = ''
  const chunk = 0x8000
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk))
  }
  return btoa(binary)
}
