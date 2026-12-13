/** Zdjęcia i próbka głosu profilu reportera: walidacja w przeglądarce i kodowanie base64 do API. */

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

export const MAX_VOICE_BYTES = 20 * 1024 * 1024
export const VOICE_EXTENSIONS = ['wav', 'mp3', 'm4a']
export const VOICE_ACCEPT = '.wav,.mp3,.m4a,audio/wav,audio/mpeg,audio/mp4,audio/x-m4a'
export const VOICE_HINT =
  'WAV, MP3 lub M4A, do 20 MB i 10 minut, z co najmniej 30 s mowy samego reportera. Długość mowy sprawdza serwer.'

/** Powód odrzucenia próbki głosu albo ``null`` (format po rozszerzeniu: typy MIME M4A bywają różne). */
export function voiceProblem(file: File): string | null {
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (!VOICE_EXTENSIONS.includes(ext)) return `${file.name}: próbka głosu musi być w formacie WAV, MP3 lub M4A.`
  if (file.size > MAX_VOICE_BYTES) return `${file.name}: próbka głosu jest większa niż 20 MB.`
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
