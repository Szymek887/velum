import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../../api/client'
import { review } from '../../api/endpoints'
import type { Analysis, ManualTrackCreate, SegmentOut, TrackOut } from '../../api/types'
import { useToast } from '../../ui/Toast'
import { analysisKey } from './analysisModel'

/**
 * Korekty redaktora. Każda jest zapisywana od razu jednym żądaniem; pamięć podręczna analizy
 * jest uaktualniana odpowiedzią serwera, bez ponownego pobrania (każdy odczyt analizy trafia
 * do audytu). Konflikt 409 (np. zadanie zatwierdził ktoś inny) odświeża zadanie i analizę.
 */
export function useCorrections(jobId: string) {
  const client = useQueryClient()
  const notify = useToast()
  const key = analysisKey(jobId)

  const patch = (fn: (a: Analysis) => Analysis) =>
    client.setQueryData<Analysis>(key, (a) => (a ? fn(a) : a))
  const putTrack = (track: TrackOut) =>
    patch((a) => ({ ...a, tracks: a.tracks.map((t) => (t.id === track.id ? track : t)) }))
  const putSegment = (segment: SegmentOut) =>
    patch((a) => ({ ...a, segments: a.segments.map((s) => (s.id === segment.id ? segment : s)) }))

  const onError = (error: Error) => {
    notify(error.message, 'error')
    if (error instanceof ApiError && (error.status === 409 || error.status === 404)) {
      void client.invalidateQueries({ queryKey: ['job', jobId] })
      void client.invalidateQueries({ queryKey: key })
    }
  }

  const setTrack = useMutation({
    mutationFn: ({ trackId, enabled }: { trackId: number; enabled: boolean }) =>
      review.setTrack(jobId, trackId, enabled),
    onSuccess: putTrack,
    onError,
  })

  const addTrack = useMutation({
    mutationFn: (body: ManualTrackCreate) => review.addTrack(jobId, body),
    onSuccess: (track) => {
      patch((a) => ({ ...a, tracks: [...a.tracks, track] }))
      notify('Dodano maskę ręczną.', 'success')
    },
    onError,
  })

  const deleteTrack = useMutation({
    mutationFn: (trackId: number) => review.deleteTrack(jobId, trackId).then(() => trackId),
    onSuccess: (trackId) => {
      patch((a) => ({ ...a, tracks: a.tracks.filter((t) => t.id !== trackId) }))
      notify('Usunięto maskę ręczną.', 'success')
    },
    onError,
  })

  const setWord = useMutation({
    mutationFn: ({ segmentId, index, redacted }: { segmentId: number; index: number; redacted: boolean }) =>
      review.setWord(jobId, segmentId, index, redacted),
    onSuccess: putSegment,
    onError,
  })

  const setSpeaker = useMutation({
    mutationFn: ({ segmentId, isReporter }: { segmentId: number; isReporter: boolean }) =>
      review.setSpeaker(jobId, segmentId, isReporter),
    onSuccess: putSegment,
    onError,
  })

  return { setTrack, addTrack, deleteTrack, setWord, setSpeaker }
}

export type Corrections = ReturnType<typeof useCorrections>
