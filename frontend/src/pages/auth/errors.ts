import { ApiError } from '../../api/client'
import { formatTime } from '../../format'

export const INVALID_CODE = 'Nieprawidłowy kod'

/** Blokada konta (423) z godziną, po której można spróbować ponownie. */
export function lockMessage(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.status !== 423) return null
  const until = (error.data as { locked_until?: string } | undefined)?.locked_until
  return until
    ? `Konto jest zablokowane po zbyt wielu próbach. Spróbuj ponownie po ${formatTime(until)}.`
    : 'Konto jest zablokowane po zbyt wielu próbach. Spróbuj ponownie później.'
}

export function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.detail : 'Coś poszło nie tak. Spróbuj ponownie.'
}

/** Sesja logowania przepadła (np. upłynął czas na drugi krok): trzeba zacząć od hasła. */
export function sessionLost(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401 && error.detail !== INVALID_CODE
}
