import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router'
import { apiFetch } from '../api/client'
import { IN_PROGRESS, JOBS_KEY } from '../api/jobs'
import type { Job, Page } from '../api/types'
import { useAuth } from '../auth/context'
import { useToast } from '../components/toast-context'

interface Options {
  /** Odpytywanie, gdy coś jest w toku (WF-23: co 3 s). */
  activeMs?: number
  /** Odpytywanie bez zadań w toku: zadanie mogło powstać w innej karcie. */
  idleMs?: number
}

const QUERY = `/api/jobs?limit=100&${IN_PROGRESS.map((s) => `status=${s}`).join('&')}`

/**
 * Powiadomienia o końcu przetwarzania (WF-23, WF-26): zadanie, które znika z listy zadań
 * w toku, jest sprawdzane i ogłaszane komunikatem z przejściem do niego.
 */
export function useJobNotifications({ activeMs = 3000, idleMs = 15000 }: Options = {}) {
  const { me } = useAuth()
  const notify = useToast()
  const navigate = useNavigate()
  const client = useQueryClient()
  const known = useRef<Map<string, string> | null>(null)

  const active = useQuery({
    queryKey: [...JOBS_KEY, 'w-toku', 'powiadomienia'],
    queryFn: () => apiFetch<Page<Job>>(QUERY),
    refetchInterval: (query) => ((query.state.data?.items.length ?? 0) > 0 ? activeMs : idleMs),
    refetchIntervalInBackground: true,
  })

  useEffect(() => {
    const items = active.data?.items
    if (!items) return
    const previous = known.current
    known.current = new Map(items.map((job) => [job.id, job.source]))
    if (!previous) return
    const finished = [...previous.keys()].filter((id) => !known.current?.has(id))
    if (finished.length === 0) return
    void client.invalidateQueries({ queryKey: JOBS_KEY })
    for (const id of finished) {
      void apiFetch<Job>(`/api/jobs/${id}`).then(
        (job) => {
          if (job.status === 'do_przegladu') {
            notify({
              title: `Analiza zakończona: ${job.source}`,
              description: 'Materiał czeka na przegląd redaktora.',
              tone: 'success',
              action: {
                label: me?.role === 'redaktor' ? 'Przejrzyj' : 'Podgląd',
                onSelect: () => navigate(`/zadania/${job.id}/przeglad`),
              },
            })
          } else if (job.status === 'gotowe') {
            notify({
              title: `Wynik gotowy: ${job.source}`,
              tone: 'success',
              action: { label: 'Pokaż na liście', onSelect: () => navigate('/zadania?stan=gotowe') },
            })
          } else if (job.status === 'blad') {
            notify({ title: `Błąd przetwarzania: ${job.source}`, description: job.error ?? undefined, tone: 'error' })
          }
        },
        () => undefined,
      )
    }
  }, [active.data, client, me?.role, navigate, notify])
}
