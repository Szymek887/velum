import type { Segment } from '../../api/types'
import { speakerNames } from './labels'

interface TranscriptProps {
  segments: Segment[]
  positionMs: number
}

/** Transkrypcja z mówcami; słowa wycięte jako „[usunięto]” z typem danych dla czytnika. */
export function Transcript({ segments, positionMs }: TranscriptProps) {
  const names = speakerNames(segments)
  return (
    <section className="panel transcript" aria-labelledby="transkrypcja">
      <h2 id="transkrypcja">Transkrypcja</h2>
      {segments.length === 0 && <p className="muted">Brak transkrypcji: nagranie nie zawiera mowy albo nie wybrano kategorii Głos.</p>}
      {segments.map((segment) => (
        <div key={segment.id} className="speech">
          <p className="speaker">{names.get(segment.speaker)}</p>
          <p className="words">
            {segment.words.map((word) => {
              const current = positionMs >= word.start_ms && positionMs < word.end_ms
              return (
                <span key={word.index} className={['word', word.redacted && 'is-cut', current && 'is-current'].filter(Boolean).join(' ')}>
                  {word.redacted ? (
                    <>
                      <span aria-hidden="true">[usunięto]</span>
                      <span className="visually-hidden">{`usunięto${word.pii_type ? `: ${word.pii_type}` : ''}`}</span>
                    </>
                  ) : (
                    word.text
                  )}{' '}
                </span>
              )
            })}
          </p>
        </div>
      ))}
    </section>
  )
}
