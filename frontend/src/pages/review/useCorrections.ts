import { useIsMutating, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiFetch } from '../../api/client'
import type { Review, Segment, Track, Word } from '../../api/types'
import { useToast } from '../../components/toast-context'
import { messageOf } from '../auth/errors'
import { reviewKey } from './reviewApi'

export interface ManualBox {
  frame: number
  x: number
  y: number
  w: number
  h: number
  last_frame?: number
}

const correctionKey = (jobId: string) => ['korekta', jobId] as const

/** Korekta zmienia wersję podglądu i liczbę korekt jak na serwerze (Task 3). */
function corrected(review: Review): Review {
  return {
    ...review,
    corrections: review.corrections + 1,
    preview: { ...review.preview, version: review.preview.version + 1 },
  }
}

function withTrack(review: Review, id: number, change: (track: Track) => Track): Review {
  return { ...review, tracks: review.tracks.map((t) => (t.id === id ? change(t) : t)) }
}

/** Trwa zapis którejś korekty: zatwierdzenie czeka, aż serwer ją przyjmie. */
export function useCorrectionPending(jobId: string) {
  return useIsMutating({ mutationKey: correctionKey(jobId) }) > 0
}

/**
 * Korekty redaktora (WF-25) zapisywane optymistycznie: widok zmienia się od razu, a po
 * odmowie serwera (np. 409, gdy zadanie zatwierdził ktoś inny) wraca do stanu sprzed korekty.
 */
export function useCorrections(jobId: string) {
  const client = useQueryClient()
  const toast = useToast()
  const key = reviewKey(jobId)

  function optimistic<V>(apply: (review: Review, vars: V) => Review) {
    return {
      mutationKey: correctionKey(jobId),
      onMutate: async (vars: V) => {
        await client.cancelQueries({ queryKey: key, exact: true })
        const previous = client.getQueryData<Review>(key)
        if (previous) client.setQueryData<Review>(key, corrected(apply(previous, vars)))
        return { previous }
      },
      onError: (error: unknown, _vars: V, context: { previous?: Review } | undefined) => {
        if (context?.previous) client.setQueryData(key, context.previous)
        toast({ title: 'Nie zapisano korekty', description: messageOf(error), tone: 'error' })
      },
      onSettled: () => {
        // Odświeżenie dopiero po ostatniej korekcie: wcześniejsze nadpisałoby te jeszcze w drodze.
        if (client.isMutating({ mutationKey: correctionKey(jobId) }) === 1) {
          void client.invalidateQueries({ queryKey: key, exact: true })
        }
      },
    }
  }

  const replaceTrack = (track: Track) => {
    client.setQueryData<Review>(key, (review) => review && withTrack(review, track.id, () => track))
  }

  const toggleTrack = useMutation({
    ...optimistic<{ track: Track; enabled: boolean }>((review, { track, enabled }) =>
      // Wyłączenie obiektu „do sprawdzenia” oznacza, że redaktor go sprawdził.
      withTrack(review, track.id, (t) => ({ ...t, enabled, needs_review: enabled ? t.needs_review : false })),
    ),
    mutationFn: ({ track, enabled }) =>
      apiFetch<Track>(`/api/jobs/${jobId}/tracks/${track.id}`, { method: 'PATCH', json: { enabled } }),
    onSuccess: replaceTrack,
  })

  const changeRange = useMutation({
    ...optimistic<{ track: Track; first: number; last: number }>((review, { track, first, last }) =>
      withTrack(review, track.id, (t) => {
        const extended = t.first_frame === null || t.last_frame === null || first < t.first_frame || last > t.last_frame
        return { ...t, first_frame: first, last_frame: last, tracking: extended ? 'w_toku' : t.tracking }
      }),
    ),
    mutationFn: ({ track, first, last }) =>
      apiFetch<Track>(`/api/jobs/${jobId}/tracks/${track.id}`, {
        method: 'PATCH',
        json: { first_frame: first, last_frame: last },
      }),
    onSuccess: replaceTrack,
  })

  const removeManual = useMutation({
    ...optimistic<Track>((review, track) => ({ ...review, tracks: review.tracks.filter((t) => t.id !== track.id) })),
    mutationFn: (track) => apiFetch<void>(`/api/jobs/${jobId}/tracks/${track.id}`, { method: 'DELETE' }),
  })

  const toggleWord = useMutation({
    ...optimistic<{ segment: Segment; word: Word; redacted: boolean }>((review, { segment, word, redacted }) => ({
      ...review,
      segments: review.segments.map((s) =>
        s.id === segment.id
          ? { ...s, words: s.words.map((w) => (w.index === word.index ? { ...w, redacted, edited: true } : w)) }
          : s,
      ),
    })),
    mutationFn: ({ segment, word, redacted }) =>
      apiFetch<Word>(`/api/jobs/${jobId}/segments/${segment.id}/words/${word.index}`, {
        method: 'PATCH',
        json: { redacted },
      }),
  })

  // Nowa ścieżka dostaje numer od serwera, więc pojawia się na liście po odpowiedzi.
  const addManual = useMutation({
    mutationKey: correctionKey(jobId),
    mutationFn: (box: ManualBox) => apiFetch<Track>(`/api/jobs/${jobId}/tracks`, { method: 'POST', json: box }),
    onSuccess: (track) => {
      client.setQueryData<Review>(key, (review) => review && corrected({ ...review, tracks: [...review.tracks, track] }))
    },
    onError: (error) => toast({ title: 'Nie dodano maski', description: messageOf(error), tone: 'error' }),
    onSettled: () => {
      if (client.isMutating({ mutationKey: correctionKey(jobId) }) === 1) {
        void client.invalidateQueries({ queryKey: key, exact: true })
      }
    },
  })

  return {
    toggleTrack: (track: Track, enabled: boolean) => toggleTrack.mutate({ track, enabled }),
    changeRange: (track: Track, first: number, last: number) => changeRange.mutate({ track, first, last }),
    removeManual: (track: Track) => removeManual.mutate(track),
    toggleWord: (segment: Segment, word: Word, redacted: boolean) => toggleWord.mutate({ segment, word, redacted }),
    addManual: (box: ManualBox) => addManual.mutate(box),
  }
}
