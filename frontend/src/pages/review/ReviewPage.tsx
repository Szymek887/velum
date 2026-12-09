import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { apiFetch } from '../../api/client'
import type { Review } from '../../api/types'
import type { Track } from '../../api/types'
import { Button } from '../../components/Button'
import { StatusBadge } from '../../components/StatusBadge'
import { formatDuration, formatTimecode, parseTimecode } from '../../format'
import { messageOf } from '../auth/errors'
import { DecisionBar } from './DecisionBar'
import { frameAt, lastFrame, timeOfFrame, type Clock } from './frameClock'
import type { Rect } from './geometry'
import { DrawLayer, ManualMaskPanel, type Until } from './ManualMaskTool'
import { draftToBox, initialDraft } from './manualMask'
import { ObjectList } from './ObjectList'
import { Player, type Mode, type PlayerHandle, type Position } from './Player'
import { RangeEditor } from './RangeEditor'
import { framesKey, hasVideo, reviewKey, settling } from './reviewApi'
import { Timeline } from './Timeline'
import { Transcript } from './Transcript'
import { useBoxes } from './useBoxes'
import { useCorrectionPending, useCorrections } from './useCorrections'
import './review.css'

/** Widok przeglądu i korekty (szkic B, WF-24). */
export function ReviewPage() {
  const { id = '' } = useParams()
  const review = useQuery({
    queryKey: reviewKey(id),
    queryFn: () => apiFetch<Review>(`/api/jobs/${id}/review`),
    refetchInterval: (query) => (query.state.data && settling(query.state.data) ? 3000 : false),
  })

  if (review.isPending) return <p role="status">Wczytywanie przeglądu…</p>
  if (review.isError) {
    return (
      <section className="page-message">
        <h1>Przegląd niedostępny</h1>
        <p>{messageOf(review.error)}</p>
        <p>
          <Link to="/zadania">Wróć do listy zadań</Link>
        </p>
      </section>
    )
  }
  return <ReviewWorkspace jobId={id} review={review.data} />
}

function ReviewWorkspace({ jobId, review }: { jobId: string; review: Review }) {
  const video = hasVideo(review)
  const frames = useQuery({
    queryKey: framesKey(jobId),
    queryFn: () => apiFetch<number[]>(`/api/jobs/${jobId}/frames`),
    enabled: video && review.preview.original,
    staleTime: Infinity,
  })
  const clock: Clock = useMemo(() => ({ times: frames.data, fps: review.media.fps }), [frames.data, review.media.fps])
  const [mode, setMode] = useState<Mode>('wynik')
  const [position, setPosition] = useState<Position>({ ms: 0, frame: 0 })
  const [selected, setSelected] = useState<number | null>(null)
  const player = useRef<PlayerHandle>(null)
  const tracks = useMemo(() => new Map(review.tracks.map((t) => [t.id, t])), [review.tracks])
  const boxesAt = useBoxes(jobId, review.preview.version, position.frame, review.media.fps, video && review.preview.original)

  const corrections = useCorrections(jobId)
  const saving = useCorrectionPending(jobId)
  const editable = review.can_edit
  const geometry = { width: review.media.width ?? 0, height: review.media.height ?? 0, rotation: review.media.rotation }
  const final = lastFrame(clock, review.media.frame_count)
  const timecode = (frame: number) => formatTimecode(timeOfFrame(frame, clock), review.media.fps)

  // Ręczna maska (WF-25): szkic ramki i chwila końcowa śledzenia.
  const [draft, setDraft] = useState<Rect | null>(null)
  const [until, setUntil] = useState<Until>({ mode: 'koniec', text: '' })
  const [rangeTrack, setRangeTrack] = useState<Track | null>(null)
  const addButton = useRef<HTMLButtonElement>(null)
  const wasDrawing = useRef(false)
  const hintId = useId()
  useEffect(() => {
    // Po zapisie albo anulowaniu fokus wraca do przycisku, od którego zaczęło się rysowanie.
    if (wasDrawing.current && !draft) addButton.current?.focus()
    wasDrawing.current = draft !== null
  }, [draft])

  const startDrawing = () => {
    player.current?.pause()
    setUntil({ mode: 'koniec', text: timecode(final) })
    setDraft(initialDraft(geometry))
  }
  const saveDrawing = () => {
    if (!draft) return
    let last: number | undefined
    if (until.mode === 'chwila') {
      const ms = parseTimecode(until.text, review.media.fps)
      if (ms === null) {
        setUntil({ ...until, error: 'Wpisz czas jako gg:mm:ss:kk, np. 00:01:05:12.' })
        return
      }
      last = Math.min(final, frameAt(ms, clock))
      if (last < position.frame) {
        setUntil({ ...until, error: 'Chwila końcowa musi być po bieżącej klatce.' })
        return
      }
    }
    corrections.addManual({ frame: position.frame, ...draftToBox(draft, geometry), ...(last === undefined ? {} : { last_frame: last }) })
    setDraft(null)
  }

  const onPosition = (next: Position) =>
    setPosition((current) => (current.frame === next.frame && Math.abs(current.ms - next.ms) < 20 ? current : next))
  const seek = (ms: number) => {
    if (video) player.current?.seekFrame(frameAt(ms, clock))
    else player.current?.seekMs(ms)
  }

  const job = review.job
  const meta = [job.container?.toUpperCase(), job.duration_s != null ? formatDuration(job.duration_s) : null].filter(Boolean).join(', ')
  return (
    <div className="review">
      <header className="review-header">
        <h1>Przegląd: {job.source}</h1>
        <p className="review-meta">
          <StatusBadge status={job.status} />
          <span>{meta}</span>
        </p>
      </header>
      <div className="review-grid">
        <div className="review-main">
          <Player
            ref={player}
            jobId={jobId}
            review={review}
            mode={mode}
            onModeChange={setMode}
            clock={clock}
            position={position}
            onPosition={onPosition}
            boxes={boxesAt(position.frame)}
            tracks={tracks}
            selected={selected}
          >
            {draft && (
              <DrawLayer media={geometry} draft={draft} onChange={setDraft} onSubmit={saveDrawing} onCancel={() => setDraft(null)} hintId={hintId} />
            )}
          </Player>
          {editable && video && review.preview.original && !draft && (
            <div className="review-tools">
              <Button ref={addButton} onClick={startDrawing}>
                Dodaj maskę ręcznie
              </Button>
              <span className="muted">Ramkę rysujesz na bieżącej klatce, a system śledzi obiekt w kolejnych.</span>
            </div>
          )}
          {draft && (
            <ManualMaskPanel
              media={geometry}
              draft={draft}
              until={until}
              onUntilChange={setUntil}
              onSubmit={saveDrawing}
              onCancel={() => setDraft(null)}
              hintId={hintId}
            />
          )}
          <Timeline review={review} clock={clock} positionMs={position.ms} onSeek={seek} />
        </div>
        <div className="review-side">
          <ObjectList
            tracks={review.tracks}
            media={review.media}
            clock={clock}
            selected={selected}
            onSelect={(track) => {
              setSelected(track.id)
              if (track.first_frame !== null) player.current?.seekFrame(track.first_frame)
            }}
            editable={editable}
            onToggle={corrections.toggleTrack}
            onEditRange={setRangeTrack}
            onRemove={corrections.removeManual}
          />
          <Transcript segments={review.segments} positionMs={position.ms} editable={editable} onToggle={corrections.toggleWord} />
        </div>
      </div>
      {editable ? (
        <DecisionBar jobId={jobId} review={review} saving={saving} />
      ) : (
        <p className="read-only-note">
          {job.status === 'do_przegladu'
            ? 'Tylko redaktor może poprawiać i zatwierdzać przegląd.'
            : 'Zadanie ma już decyzję, przegląd jest tylko do odczytu.'}
        </p>
      )}
      {rangeTrack && (
        <RangeEditor
          track={rangeTrack}
          media={review.media}
          clock={clock}
          frame={position.frame}
          onSave={(first, last) => corrections.changeRange(rangeTrack, first, last)}
          onClose={() => setRangeTrack(null)}
        />
      )}
    </div>
  )
}
