import { AlertTriangle, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { formatTimecode, plural } from '../../format'
import { Button } from '../../ui/Button'
import { ConfirmDialog } from '../../ui/Dialog'
import { CheckboxField } from '../../ui/fields'
import { EmptyState } from '../../ui/parts'
import type { ReviewModel, TrackView } from './analysisModel'
import styles from './ReviewPanels.module.css'
import type { Corrections } from './useCorrections'

interface Props {
  model: ReviewModel
  canEdit: boolean
  corrections: Corrections
  selectedId: number | null
  onSelect: (trackId: number) => void
  onSeek: (seconds: number) => void
}

/** Lista wykrytych obiektów: osoby i elementy do sprawdzenia najpierw, potem w kolejności analizy. */
export function ObjectsPanel({ model, canEdit, corrections, selectedId, onSelect, onSeek }: Props) {
  const [toDelete, setToDelete] = useState<TrackView | null>(null)
  const ordered = [...model.tracks].sort(
    (a, b) => Number(b.track.needs_review) - Number(a.track.needs_review),
  )
  const pendingToggle = corrections.setTrack.isPending ? corrections.setTrack.variables?.trackId : undefined
  const reviewCount = model.tracks.filter((t) => t.track.needs_review).length

  if (model.tracks.length === 0) {
    return (
      <EmptyState title="Brak wykrytych obiektów">
        {model.hasVideo && canEdit ? 'Jeśli w kadrze jest coś do ukrycia, dodaj maskę ręczną.' : null}
      </EmptyState>
    )
  }

  return (
    <>
      {reviewCount > 0 && (
        <p className={styles.notice}>
          <AlertTriangle aria-hidden="true" size={16} /> Do sprawdzenia: {reviewCount} — wykrycie z niską pewnością.
        </p>
      )}
      <ul className={styles.list} aria-label="Wykryte obiekty">
        {ordered.map((tv) => {
          const { track } = tv
          const first = tv.spans[0]
          const last = tv.spans[tv.spans.length - 1]
          return (
            <li
              key={track.id}
              className={styles.item}
              data-selected={track.id === selectedId || undefined}
              data-category={track.category}
            >
              <div className={styles.itemHead}>
                <button
                  type="button"
                  className={styles.link}
                  onClick={() => {
                    onSelect(track.id)
                    if (first) onSeek(first.start)
                  }}
                >
                  {tv.label}
                </button>
                {track.needs_review && (
                  <span className={styles.flag}>
                    <AlertTriangle aria-hidden="true" size={14} /> do sprawdzenia
                  </span>
                )}
                {track.is_reporter && <span className={styles.tag}>reporter</span>}
                {track.source === 'redaktor' && <span className={styles.tag}>dodana ręcznie</span>}
              </div>
              <p className={`${styles.meta} tabular`}>
                {first ? `${formatTimecode(first.start)}–${formatTimecode(last.end)}` : 'brak klatek'}
                {track.source === 'auto' ? ` · pewność ${Math.round(track.confidence * 100)}%` : ''}
                {tv.spans.length > 1 ? ` · ${tv.spans.length} ${plural(tv.spans.length, 'odcinek', 'odcinki', 'odcinków')}` : ''}
              </p>
              {canEdit ? (
                <div className={styles.itemActions}>
                  <CheckboxField
                    label={
                      <>
                        Maskuj{' '}
                        <span className="visually-hidden">{tv.label}</span>
                      </>
                    }
                    checked={track.enabled}
                    disabled={pendingToggle === track.id}
                    onChange={(e) => corrections.setTrack.mutate({ trackId: track.id, enabled: e.target.checked })}
                  />
                  {track.source === 'redaktor' && (
                    <Button variant="ghost" onClick={() => setToDelete(tv)}>
                      <Trash2 aria-hidden="true" size={16} /> Usuń{' '}
                      <span className="visually-hidden">{tv.label}</span>
                    </Button>
                  )}
                </div>
              ) : (
                <p className={styles.meta}>{track.enabled ? 'Będzie zamaskowany' : 'Bez maski'}</p>
              )}
            </li>
          )
        })}
      </ul>
      <ConfirmDialog
        open={toDelete !== null}
        onOpenChange={(open) => !open && setToDelete(null)}
        title="Usunąć maskę ręczną?"
        description={`${toDelete?.label ?? ''} zniknie z wyniku. Maski wykryte automatycznie można tylko wyłączyć.`}
        confirmLabel="Usuń maskę"
        danger
        pending={corrections.deleteTrack.isPending}
        onConfirm={() => {
          if (!toDelete) return
          corrections.deleteTrack.mutate(toDelete.track.id, { onSettled: () => setToDelete(null) })
        }}
      />
    </>
  )
}
