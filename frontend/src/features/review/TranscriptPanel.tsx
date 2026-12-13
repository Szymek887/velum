import { formatTimecode } from '../../format'
import { CheckboxField } from '../../ui/fields'
import { EmptyState } from '../../ui/parts'
import type { ReviewModel } from './analysisModel'
import styles from './ReviewPanels.module.css'
import type { Corrections } from './useCorrections'

interface Props {
  model: ReviewModel
  time: number
  canEdit: boolean
  corrections: Corrections
  onSeek: (seconds: number) => void
}

/**
 * Transkrypcja z podziałem na mówców. Słowo oznaczone do wycięcia jest przekreślone; redaktor
 * klika słowo, żeby je wyciąć albo przywrócić, i wskazuje wypowiedzi reportera (głos bez zmiany).
 */
export function TranscriptPanel({ model, time, canEdit, corrections, onSeek }: Props) {
  const pendingWord = corrections.setWord.isPending ? corrections.setWord.variables : undefined
  const pendingSpeaker = corrections.setSpeaker.isPending ? corrections.setSpeaker.variables?.segmentId : undefined

  if (model.segments.length === 0) {
    return <EmptyState title="Brak transkrypcji">W tym zadaniu nie analizowano głosu albo nikt nie mówi.</EmptyState>
  }

  return (
    <>
      <p className={styles.notice}>
        {canEdit
          ? 'Przekreślone słowa zostaną wycięte (bip albo cisza). Kliknij słowo, żeby je wyciąć lub przywrócić.'
          : 'Przekreślone słowa zostaną wycięte (bip albo cisza).'}{' '}
        Głos osób innych niż reporter zostanie zmieniony.
      </p>
      <ol className={styles.list} aria-label="Transkrypcja">
        {model.segments.map(({ segment, speakerLabel }) => {
          const current = time * 1000 >= segment.start_ms && time * 1000 < segment.end_ms
          return (
            <li
              key={segment.id}
              className={styles.item}
              data-current={current || undefined}
              aria-current={current ? 'time' : undefined}
            >
              <div className={styles.itemHead}>
                <button
                  type="button"
                  className={`${styles.link} tabular`}
                  onClick={() => onSeek(segment.start_ms / 1000)}
                  aria-label={`Przejdź do ${formatTimecode(segment.start_ms / 1000)}, ${speakerLabel}`}
                >
                  {formatTimecode(segment.start_ms / 1000)}
                </button>
                <strong>{speakerLabel}</strong>
              </div>
              {segment.words.length > 0 ? (
                <p className={styles.words}>
                  {segment.words.map((w, index) => {
                    const pii = w.is_pii ? `(dane osobowe${w.pii_type ? `: ${w.pii_type}` : ''})` : ''
                    const content = (
                      <>
                        {w.text}
                        {pii && (
                          <>
                            {' '}
                            <span className="visually-hidden">{pii}</span>
                          </>
                        )}
                      </>
                    )
                    return canEdit ? (
                      <button
                        key={index}
                        type="button"
                        className={styles.word}
                        data-pii={w.is_pii || undefined}
                        aria-pressed={w.redacted}
                        disabled={pendingWord?.segmentId === segment.id && pendingWord.index === index}
                        title={w.redacted ? 'Wycięte — kliknij, aby przywrócić' : 'Kliknij, aby wyciąć'}
                        onClick={() =>
                          corrections.setWord.mutate({ segmentId: segment.id, index, redacted: !w.redacted })
                        }
                      >
                        {content}
                      </button>
                    ) : (
                      <span key={index} className={styles.word} data-pii={w.is_pii || undefined} data-redacted={w.redacted || undefined}>
                        {content}
                        {w.redacted && (
                          <>
                            {' '}
                            <span className="visually-hidden">(wycięte)</span>
                          </>
                        )}
                      </span>
                    )
                  })}
                </p>
              ) : (
                <p className={styles.meta}>
                  {segment.is_reporter
                    ? 'Brak rozpoznanych słów.'
                    : 'Brak rozpoznanych słów — wypowiedź zostanie wycięta w całości.'}
                </p>
              )}
              {canEdit ? (
                <CheckboxField
                  label={
                    <>
                      Głos reportera (bez zmiany)
                      <span className="visually-hidden">{`, ${formatTimecode(segment.start_ms / 1000)}`}</span>
                    </>
                  }
                  checked={segment.is_reporter}
                  disabled={pendingSpeaker === segment.id}
                  onChange={(e) => corrections.setSpeaker.mutate({ segmentId: segment.id, isReporter: e.target.checked })}
                />
              ) : null}
            </li>
          )
        })}
      </ol>
    </>
  )
}
