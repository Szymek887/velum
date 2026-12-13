import { useId, useRef, useState, type KeyboardEvent } from 'react'
import type { Segment, Word } from '../../api/types'
import { LANGUAGE_LABEL, speakerNames } from './labels'

interface TranscriptProps {
  segments: Segment[]
  positionMs: number
  editable: boolean
  onToggle?: (segment: Segment, word: Word, redacted: boolean) => void
}

function wordLabel(word: Word) {
  if (!word.redacted) return `Wytnij słowo „${word.text}”`
  return `Przywróć słowo „${word.text}”${word.pii_type ? ` (${word.pii_type})` : ''}`
}

/**
 * Transkrypcja z mówcami (szkic B). Słowo wycięte stoi na czarnym pasku. W trybie edycji
 * każde słowo przełącza wycięcie, a cała transkrypcja to jeden przystanek tabulatora
 * z nawigacją strzałkami (roving tabindex).
 */
export function Transcript({ segments, positionMs, editable, onToggle }: TranscriptProps) {
  const names = speakerNames(segments)
  const editedId = useId()
  const [active, setActive] = useState(0)
  const buttons = useRef<(HTMLButtonElement | null)[]>([])
  // Numer słowa w całej transkrypcji: pozycja przystanku tabulatora i cel strzałek.
  const offsets = segments.reduce<number[]>((acc, _segment, i) => {
    acc.push(i === 0 ? 0 : acc[i - 1] + segments[i - 1].words.length)
    return acc
  }, [])

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const count = buttons.current.length
    const moves: Record<string, number> = {
      ArrowRight: active + 1,
      ArrowDown: active + 1,
      ArrowLeft: active - 1,
      ArrowUp: active - 1,
      Home: 0,
      End: count - 1,
    }
    if (!(event.key in moves)) return
    event.preventDefault()
    const next = Math.max(0, Math.min(count - 1, moves[event.key]))
    setActive(next)
    buttons.current[next]?.focus()
  }

  return (
    <section className="panel transcript" aria-labelledby="transkrypcja">
      <h2 id="transkrypcja">Transkrypcja</h2>
      {segments.length === 0 && <p className="muted">Brak transkrypcji: nagranie nie zawiera mowy albo nie wybrano kategorii Głos.</p>}
      {editable && segments.length > 0 && (
        <p className="muted transcript-hint">Wybierz słowo, aby je wyciąć z nagrania albo przywrócić.</p>
      )}
      <span id={editedId} hidden>
        zmienione ręcznie
      </span>
      <div onKeyDown={editable ? onKeyDown : undefined}>
        {segments.map((segment, segmentIndex) => (
          <div key={segment.id} className="speech">
            <p className="speaker">
              {names.get(segment.speaker)}
              {segment.language && (
                <span className="segment-language">
                  {` · ${LANGUAGE_LABEL[segment.language]}`}
                </span>
              )}
            </p>
            <p className="words">
              {segment.words.map((word, wordIndex) => {
                const index = offsets[segmentIndex] + wordIndex
                const current = positionMs >= word.start_ms && positionMs < word.end_ms
                const className = ['word', word.redacted && 'is-cut', current && 'is-current', word.edited && 'is-edited']
                  .filter(Boolean)
                  .join(' ')
                if (!editable) {
                  return (
                    <span key={word.index}>
                      <span className={className}>
                        {word.text}
                        {word.redacted && <span className="visually-hidden">{` (wycięte${word.pii_type ? `: ${word.pii_type}` : ''})`}</span>}
                      </span>{' '}
                    </span>
                  )
                }
                return (
                  <span key={word.index}>
                    <button
                      type="button"
                      ref={(element) => {
                        buttons.current[index] = element
                      }}
                      className={className}
                      tabIndex={index === active ? 0 : -1}
                      aria-pressed={word.redacted}
                      aria-label={wordLabel(word)}
                      aria-describedby={word.edited ? editedId : undefined}
                      onFocus={() => setActive(index)}
                      onClick={() => onToggle?.(segment, word, !word.redacted)}
                    >
                      {word.text}
                    </button>{' '}
                  </span>
                )
              })}
            </p>
          </div>
        ))}
      </div>
    </section>
  )
}
