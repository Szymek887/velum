import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import type { JobFilter } from '../../../api/endpoints'
import { jobs } from '../../../api/endpoints'
import type { Job, JobStatus, Page } from '../../../api/types'
import { ACTIVE_STATUSES } from '../../../teksty'
import { useToast } from '../../../ui/Toast'

export const POLL_MS = 2000

/** Komunikat o zmianie stanu, którą użytkownik powinien zauważyć (WF-11). */
export function transitionMessage(job: Job, before: JobStatus): { text: string; tone: 'success' | 'error' } | null {
  if (before === job.status) return null
  if (job.status === 'do_przegladu') return { text: `Analiza zakończona: ${job.source}. Zadanie czeka na przegląd.`, tone: 'success' }
  if (job.status === 'gotowe') return { text: `Wynik gotowy do pobrania: ${job.source}.`, tone: 'success' }
  if (job.status === 'blad') return { text: `Błąd przetwarzania: ${job.source}. ${job.error ?? ''}`.trim(), tone: 'error' }
  return null
}

/**
 * Lista zadań odświeżana co 2 s, dopóki któreś jest w toku. TanStack Query nie odpytuje
 * na niewidocznej karcie (``refetchIntervalInBackground`` jest wyłączone).
 */
export function useJobsPolling(filter: JobFilter) {
  const notify = useToast()
  const seen = useRef(new Map<string, JobStatus>())

  const query = useQuery({
    queryKey: ['jobs', filter],
    queryFn: () => jobs.list(filter),
    placeholderData: keepPreviousData,
    refetchInterval: (q) => {
      const data = q.state.data as Page<Job> | undefined
      return data?.items.some((job) => ACTIVE_STATUSES.includes(job.status)) ? POLL_MS : false
    },
  })

  useEffect(() => {
    if (!query.data) return
    for (const job of query.data.items) {
      const before = seen.current.get(job.id)
      if (before !== undefined) {
        const message = transitionMessage(job, before)
        if (message) notify(message.text, message.tone)
      }
      seen.current.set(job.id, job.status)
    }
  }, [query.data, notify])

  return query
}
