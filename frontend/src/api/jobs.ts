import type { JobStatus, Role } from './types'

/** Stany, w których zadanie jest jeszcze przetwarzane. */
export const IN_PROGRESS: readonly JobStatus[] = ['w_kolejce', 'analiza', 'zatwierdzone', 'eksport']

/** Stany, w których widok przeglądu ma dane (backend `review.READABLE`). */
export const REVIEWABLE: readonly JobStatus[] = ['do_przegladu', 'zatwierdzone', 'eksport', 'gotowe', 'odrzucone']

export const CREATORS: readonly Role[] = ['operator', 'redaktor']

export function isInProgress(status: JobStatus) {
  return IN_PROGRESS.includes(status)
}

export const JOBS_KEY = ['jobs'] as const
