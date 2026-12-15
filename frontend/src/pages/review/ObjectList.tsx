import { useState } from 'react'
import type { Media, Track, TrackCategory } from '../../api/types'
import { Checkbox } from '../../components/Checkbox'
import { Select } from '../../components/Select'
import { Timecode } from '../../components/Timecode'
import { timeOfFrame, type Clock } from './frameClock'
import { trackFlags, trackName } from './labels'

type CategoryFilter = 'wszystkie' | TrackCategory

const CATEGORY_FILTERS = [
  { value: 'wszystkie', label: 'Wszystkie' },
  { value: 'twarz', label: 'Twarze' },
  { value: 'tablica', label: 'Tablice' },
  { value: 'tekst', label: 'Tekst' },
  { value: 'recznie', label: 'Ręczne maski' },
] as const satisfies readonly { value: CategoryFilter; label: string }[]

interface ObjectListProps {
  tracks: Track[]
  media: Media
  clock: Clock
  selected: number | null
  onSelect: (track: Track) => void
  /** Korekty dostępne (redaktor, zadanie w przeglądzie). */
  editable: boolean
  onToggle?: (track: Track, enabled: boolean) => void
  onEditRange?: (track: Track) => void
  onRemove?: (track: Track) => void
}

/**
 * Wykryte obiekty (szkic B): przełącznik maski, zakres czasu i oznaczenia tekstem, nie tylko
 * kolorem. Nazwa przewija odtwarzacz do pierwszej klatki obiektu.
 */
export function ObjectList({ tracks, media, clock, selected, onSelect, editable, onToggle, onEditRange, onRemove }: ObjectListProps) {
  const [category, setCategory] = useState<CategoryFilter>('wszystkie')
  const [onlyReview, setOnlyReview] = useState(false)
  const shown = tracks.filter((t) => (category === 'wszystkie' || t.category === category) && (!onlyReview || t.needs_review))
  const video = media.video_codec !== 'brak'

  return (
    <section className="panel objects" aria-labelledby="obiekty">
      <h2 id="obiekty">Wykryte obiekty ({tracks.length})</h2>
      {tracks.length > 0 && (
        <div className="object-filters">
          <Select label="Kategoria" value={category} options={CATEGORY_FILTERS} onChange={setCategory} />
          <Checkbox label="Tylko do sprawdzenia" checked={onlyReview} onCheckedChange={setOnlyReview} />
        </div>
      )}
      {tracks.length === 0 && <p className="muted">Analiza nie wykryła obiektów do zamaskowania.</p>}
      {tracks.length > 0 && shown.length === 0 && <p className="muted">Żaden obiekt nie pasuje do filtrów.</p>}
      {shown.length < tracks.length && shown.length > 0 && (
        <p className="muted object-count">
          Pokazano {shown.length} z {tracks.length}.
        </p>
      )}
      <ul className="object-list">
        {shown.map((track) => {
          const name = trackName(track)
          return (
            <li key={track.id} className={selected === track.id ? 'object is-selected' : 'object'}>
              <span className={`object-swatch cat-${track.category}${track.enabled ? '' : ' is-off'}`} aria-hidden="true" />
              <button type="button" className="object-name" onClick={() => onSelect(track)}>
                {name}
              </button>
              {editable ? (
                <button
                  type="button"
                  role="switch"
                  aria-checked={track.enabled}
                  aria-label={`Maska: ${name}`}
                  className="mask-switch"
                  onClick={() => onToggle?.(track, !track.enabled)}
                >
                  <span className="mask-switch-track" aria-hidden="true">
                    <span className="mask-switch-thumb" />
                  </span>
                  <span aria-hidden="true">{track.enabled ? 'maska' : 'bez maski'}</span>
                </button>
              ) : (
                <span className="object-state">{track.enabled ? 'maska włączona' : 'bez maski'}</span>
              )}
              {track.first_frame !== null && track.last_frame !== null && video && (
                <span className="object-range">
                  <Timecode ms={timeOfFrame(track.first_frame, clock)} />–<Timecode ms={timeOfFrame(track.last_frame, clock)} />
                </span>
              )}
              {trackFlags(track).map((flag) => (
                <span key={flag} className={`flag flag-${flag.replace(/\s/g, '-')}`}>
                  {flag}
                </span>
              ))}
              {editable && (
                <span className="object-actions">
                  {video && track.first_frame !== null && (
                    <button type="button" className="link-button" aria-label={`Zmień zakres: ${name}`} onClick={() => onEditRange?.(track)}>
                      Zmień zakres
                    </button>
                  )}
                  {track.source === 'redaktor' && (
                    <button type="button" className="link-button is-danger" aria-label={`Usuń: ${name}`} onClick={() => onRemove?.(track)}>
                      Usuń
                    </button>
                  )}
                </span>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
