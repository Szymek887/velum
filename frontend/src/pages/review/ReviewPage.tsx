import { useQuery } from '@tanstack/react-query'
import { useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { apiFetch } from '../../api/client'
import type { Review } from '../../api/types'
import { StatusBadge } from '../../components/StatusBadge'
import { formatDuration } from '../../format'
import { messageOf } from '../auth/errors'
import { frameAt, type Clock } from './frameClock'
import { ObjectList } from './ObjectList'
import { Player, type Mode, type PlayerHandle, type Position } from './Player'
import { framesKey, hasVideo, reviewKey, settling } from './reviewApi'
import { Timeline } from './Timeline'
import { Transcript } from './Transcript'
import { useBoxes } from './useBoxes'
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
          />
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
          />
          <Transcript segments={review.segments} positionMs={position.ms} />
        </div>
      </div>
    </div>
  )
}
