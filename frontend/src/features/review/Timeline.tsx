import { AlertTriangle } from 'lucide-react'
import type { MouseEvent } from 'react'
import { formatTimecode, plural } from '../../format'
import { TRACK_CATEGORY } from '../../teksty'
import { CATEGORY_ORDER, type ReviewModel, type Span } from './analysisModel'
import styles from './Timeline.module.css'

interface Props {
  model: ReviewModel
  time: number
  selectedId: number | null
  onSeek: (seconds: number) => void
  onSelect: (trackId: number) => void
}

function place(span: Span, duration: number) {
  const left = (span.start / duration) * 100
  const width = Math.max(((span.end - span.start) / duration) * 100, 0.4)
  return { left: `${left}%`, width: `${width}%` }
}

const range = (span: Span) => `${formatTimecode(span.start)}–${formatTimecode(span.end)}`

/**
 * Oś czasu: wiersz na kategorię obiektów i wiersz mowy z zaznaczonymi wycięciami.
 * Każdy element jest przyciskiem z opisem i czasem, więc oś obsługuje się też z klawiatury.
 */
export function Timeline({ model, time, selectedId, onSeek, onSelect }: Props) {
  const duration = Math.max(model.duration, 0.001)

  const seekFromPointer = (e: MouseEvent<HTMLDivElement>) => {
    if (e.target !== e.currentTarget) return
    const rect = e.currentTarget.getBoundingClientRect()
    if (rect.width > 0) onSeek(((e.clientX - rect.left) / rect.width) * duration)
  }

  const rows = CATEGORY_ORDER.map((category) => ({
    category,
    tracks: model.tracks.filter((t) => t.track.category === category),
  })).filter((r) => r.tracks.length > 0)

  const playhead = <span className={styles.playhead} style={{ left: `${(time / duration) * 100}%` }} aria-hidden="true" />

  return (
    <section className={styles.timeline} aria-label="Oś czasu">
      <div className={styles.ruler} aria-hidden="true">
        {[0, 0.25, 0.5, 0.75, 1].map((f) => (
          <span key={f} style={{ left: `${f * 100}%` }}>
            {formatTimecode(f * model.duration)}
          </span>
        ))}
      </div>

      {rows.map(({ category, tracks }) => (
        <div className={styles.row} key={category}>
          <span className={styles.rowLabel}>{TRACK_CATEGORY[category]}</span>
          <div className={styles.lane} onClick={seekFromPointer}>
            <ul className={styles.items} aria-label={`${TRACK_CATEGORY[category]} — obiekty`}>
              {tracks.flatMap((tv) =>
                tv.spans.map((span, i) => {
                  const state = [
                    tv.track.enabled ? null : 'maska wyłączona',
                    tv.track.needs_review ? 'do sprawdzenia' : null,
                    tv.track.is_reporter ? 'reporter' : null,
                  ].filter(Boolean)
                  return (
                    <li key={`${tv.track.id}-${i}`}>
                      <button
                        type="button"
                        className={styles.bar}
                        data-category={category}
                        data-disabled={!tv.track.enabled || undefined}
                        data-selected={tv.track.id === selectedId || undefined}
                        style={place(span, duration)}
                        aria-pressed={tv.track.id === selectedId}
                        aria-label={`${tv.label}, ${range(span)}${state.length ? `, ${state.join(', ')}` : ''}`}
                        title={`${tv.label} ${range(span)}`}
                        onClick={() => {
                          onSelect(tv.track.id)
                          onSeek(span.start)
                        }}
                      >
                        {tv.track.needs_review && <AlertTriangle aria-hidden="true" size={12} />}
                      </button>
                    </li>
                  )
                }),
              )}
            </ul>
            {playhead}
          </div>
        </div>
      ))}

      {model.segments.length > 0 && (
        <div className={styles.row}>
          <span className={styles.rowLabel}>Mowa</span>
          <div className={styles.lane} onClick={seekFromPointer}>
            <ul className={styles.items} aria-label="Wypowiedzi">
              {model.segments.map(({ segment, speakerLabel }) => {
                const span = { start: segment.start_ms / 1000, end: segment.end_ms / 1000 }
                return (
                  <li key={segment.id}>
                    <button
                      type="button"
                      className={styles.segment}
                      data-reporter={segment.is_reporter || undefined}
                      style={place(span, duration)}
                      aria-label={`${speakerLabel}, ${range(span)}`}
                      title={`${speakerLabel} ${range(span)}`}
                      onClick={() => onSeek(span.start)}
                    >
                      {speakerLabel}
                    </button>
                  </li>
                )
              })}
            </ul>
            {model.cuts.map((cut, i) => (
              <span key={i} className={styles.cut} style={place(cut, duration)} aria-hidden="true" />
            ))}
            {playhead}
          </div>
        </div>
      )}

      {model.cuts.length > 0 && (
        <p className={styles.legend}>
          <span className={styles.cutSwatch} aria-hidden="true" /> Wycięty dźwięk:{' '}
          {model.cuts.length} {plural(model.cuts.length, 'fragment', 'fragmenty', 'fragmentów')}
        </p>
      )}
    </section>
  )
}
