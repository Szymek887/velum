import { useRef, type KeyboardEvent, type PointerEvent } from 'react'
import type { Review, Track } from '../../api/types'
import { formatTimecode } from '../../format'
import { timeOfFrame, type Clock } from './frameClock'
import { trackName } from './labels'

interface Block {
  key: string
  start: number
  end: number
  title: string
  off?: boolean
  reporter?: boolean
}

interface Lane {
  key: string
  label: string
  blocks: Block[]
}

/** Najkrótszy widoczny blok: słowo trwa ułamek sekundy, a ma być widoczne na osi. */
const MIN_WIDTH_PCT = 0.3

function trackBlocks(tracks: Track[], clock: Clock, frameMs: number): Block[] {
  return tracks
    .filter((t) => t.first_frame !== null && t.last_frame !== null)
    .map((t) => ({
      key: `t${t.id}`,
      start: timeOfFrame(t.first_frame as number, clock),
      end: timeOfFrame(t.last_frame as number, clock) + frameMs,
      title: trackName(t),
      off: !t.enabled,
      reporter: t.is_reporter && !t.enabled,
    }))
}

function lanes(review: Review, clock: Clock): Lane[] {
  const fps = review.media.fps
  const frameMs = fps ? (1000 * fps[1]) / fps[0] : 40
  const of = (...categories: Track['category'][]) => review.tracks.filter((t) => categories.includes(t.category))
  const words = review.segments.flatMap((segment) =>
    segment.words
      .filter((word) => word.redacted)
      .map((word) => ({ key: `w${segment.id}-${word.index}`, start: word.start_ms, end: word.end_ms, title: word.text })),
  )
  return [
    { key: 'twarze', label: 'Twarze', blocks: trackBlocks(of('twarz'), clock, frameMs) },
    { key: 'tekst', label: 'Tekst i tablice', blocks: trackBlocks(of('tekst', 'tablica'), clock, frameMs) },
    { key: 'recznie', label: 'Ręczne', blocks: trackBlocks(of('recznie'), clock, frameMs) },
    {
      key: 'glos',
      label: 'Głos',
      blocks: review.segments
        .filter((s) => !s.is_reporter)
        .map((s) => ({ key: `s${s.id}`, start: s.start_ms, end: s.end_ms, title: 'Głos osoby postronnej' })),
    },
    { key: 'wyciete', label: 'Wycięte słowa', blocks: words },
  ]
}

interface TimelineProps {
  review: Review
  clock: Clock
  positionMs: number
  onSeek: (ms: number) => void
}

/**
 * Oś czasu (szkic B): pasy kategorii z blokami ścieżek i głowica odtwarzania. Z klawiatury
 * to suwak pozycji; bloki są tylko obrazem – obiekty obsługuje się na liście obiektów.
 */
export function Timeline({ review, clock, positionMs, onSeek }: TimelineProps) {
  const track = useRef<HTMLDivElement>(null)
  const duration = Math.max(1, review.media.duration_ms)
  const fps = review.media.fps
  const pct = (ms: number) => `${(Math.max(0, Math.min(ms, duration)) / duration) * 100}%`

  const seekFromPointer = (event: PointerEvent<HTMLDivElement>) => {
    const box = track.current?.getBoundingClientRect()
    if (!box || box.width === 0) return
    onSeek(((event.clientX - box.left) / box.width) * duration)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const steps: Record<string, number> = {
      ArrowRight: 1000,
      ArrowUp: 1000,
      ArrowLeft: -1000,
      ArrowDown: -1000,
      PageUp: 10000,
      PageDown: -10000,
    }
    if (event.key === 'Home') onSeek(0)
    else if (event.key === 'End') onSeek(duration)
    else if (event.key in steps) onSeek(positionMs + steps[event.key] * (event.shiftKey ? 10 : 1))
    else return
    event.preventDefault()
  }

  const all = lanes(review, clock)
  return (
    <section className="timeline on-stol" aria-labelledby="os-czasu">
      <h2 id="os-czasu" className="timeline-title">
        Oś czasu
      </h2>
      <div className="timeline-grid">
        <ul className="timeline-labels" aria-hidden="true">
          {all.map((lane) => (
            <li key={lane.key}>{lane.label}</li>
          ))}
        </ul>
        <div
          ref={track}
          className="timeline-track"
          role="slider"
          tabIndex={0}
          aria-label="Pozycja odtwarzania"
          aria-valuemin={0}
          aria-valuemax={Math.round(duration)}
          aria-valuenow={Math.round(positionMs)}
          aria-valuetext={formatTimecode(positionMs, fps)}
          onKeyDown={onKeyDown}
          onPointerDown={(event) => {
            event.currentTarget.setPointerCapture?.(event.pointerId)
            seekFromPointer(event)
          }}
          onPointerMove={(event) => {
            if (event.buttons === 1) seekFromPointer(event)
          }}
        >
          {all.map((lane) => (
            <div key={lane.key} className={`timeline-lane lane-${lane.key}`}>
              {lane.blocks.map((block) => (
                <span
                  key={block.key}
                  className={['timeline-block', block.off && 'is-off', block.reporter && 'is-reporter'].filter(Boolean).join(' ')}
                  style={{ left: pct(block.start), width: `max(${pct(block.end - block.start)}, ${MIN_WIDTH_PCT}%)` }}
                  title={block.title}
                />
              ))}
            </div>
          ))}
          <span className="playhead" style={{ left: pct(positionMs) }} />
        </div>
      </div>
    </section>
  )
}
