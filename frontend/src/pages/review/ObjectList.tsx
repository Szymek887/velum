import type { Media, Track } from '../../api/types'
import { Timecode } from '../../components/Timecode'
import { timeOfFrame, type Clock } from './frameClock'
import { trackFlags, trackName } from './labels'

interface ObjectListProps {
  tracks: Track[]
  media: Media
  clock: Clock
  selected: number | null
  onSelect: (track: Track) => void
}

/** Wykryte obiekty (szkic B): nazwa, zakres czasu i oznaczenia tekstem, nie tylko kolorem. */
export function ObjectList({ tracks, media, clock, selected, onSelect }: ObjectListProps) {
  return (
    <section className="panel objects" aria-labelledby="obiekty">
      <h2 id="obiekty">Wykryte obiekty ({tracks.length})</h2>
      {tracks.length === 0 && <p className="muted">Analiza nie wykryła obiektów do zamaskowania.</p>}
      <ul className="object-list">
        {tracks.map((track) => (
          <li key={track.id} className={selected === track.id ? 'object is-selected' : 'object'}>
            <span className={`object-swatch cat-${track.category}${track.enabled ? '' : ' is-off'}`} aria-hidden="true" />
            <button type="button" className="object-name" onClick={() => onSelect(track)}>
              {trackName(track)}
            </button>
            {track.first_frame !== null && track.last_frame !== null && media.video_codec !== 'brak' && (
              <span className="object-range">
                <Timecode ms={timeOfFrame(track.first_frame, clock)} />–<Timecode ms={timeOfFrame(track.last_frame, clock)} />
              </span>
            )}
            <span className="object-state">{track.enabled ? 'maska włączona' : 'bez maski'}</span>
            {trackFlags(track).map((flag) => (
              <span key={flag} className={`flag flag-${flag.replace(/\s/g, '-')}`}>
                {flag}
              </span>
            ))}
          </li>
        ))}
      </ul>
    </section>
  )
}
