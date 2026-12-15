import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { Button } from '../../components/Button'
import { TextField } from '../../components/Field'
import { RadioGroup } from '../../components/RadioGroup'
import { contentRect, displaySize, type FrameGeometry, type Rect, type Size } from './geometry'
import { describeDraft, keyStep, largeEnough, moveDraft, resizeDraft, spanDraft } from './manualMask'

export type UntilMode = 'koniec' | 'chwila'

export interface Until {
  mode: UntilMode
  text: string
  error?: string
}

interface DrawLayerProps {
  media: FrameGeometry
  draft: Rect
  onChange: (draft: Rect) => void
  onSubmit: () => void
  onCancel: () => void
  hintId: string
}

/**
 * Warstwa rysowania nad obrazem: przeciągnięcie myszą albo klawiatura (WCAG 2.1.1).
 * Własne klawisze (`data-own-keys`) nie trafiają do skrótów odtwarzacza.
 */
export function DrawLayer({ media, draft, onChange, onSubmit, onCancel, hintId }: DrawLayerProps) {
  const layer = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState<Size>({ w: 0, h: 0 })
  const drag = useRef<{ start: [number, number]; before: Rect } | null>(null)
  const picture = displaySize(media)
  const area = contentRect(size, picture)
  const scale = picture.w ? area.w / picture.w : 0

  useEffect(() => {
    const element = layer.current
    if (!element) return
    element.focus()
    const observer = new ResizeObserver(([entry]) => setSize({ w: entry.contentRect.width, h: entry.contentRect.height }))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  const toPicture = (event: PointerEvent<HTMLDivElement>): [number, number] => {
    const box = event.currentTarget.getBoundingClientRect()
    return [(event.clientX - box.left - area.x) / scale, (event.clientY - box.top - area.y) / scale]
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = keyStep(media)
    const arrows: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0],
      ArrowRight: [step, 0],
      ArrowUp: [0, -step],
      ArrowDown: [0, step],
    }
    if (event.key in arrows) {
      const [dx, dy] = arrows[event.key]
      onChange(event.shiftKey ? resizeDraft(draft, dx, dy, media) : moveDraft(draft, dx, dy, media))
    } else if (event.key === 'Enter') {
      onSubmit()
    } else if (event.key === 'Escape') {
      onCancel()
    } else {
      return
    }
    event.preventDefault()
    event.stopPropagation()
  }

  return (
    <div
      ref={layer}
      className="draw-layer"
      role="application"
      aria-label="Rysowanie ręcznej maski"
      aria-describedby={hintId}
      tabIndex={0}
      data-own-keys
      onKeyDown={onKeyDown}
      onPointerDown={(event) => {
        if (!scale) return
        event.currentTarget.setPointerCapture?.(event.pointerId)
        drag.current = { start: toPicture(event), before: draft }
      }}
      onPointerMove={(event) => {
        if (drag.current) onChange(spanDraft(drag.current.start, toPicture(event), media))
      }}
      onPointerUp={(event) => {
        const current = drag.current
        drag.current = null
        if (!current) return
        const drawn = spanDraft(current.start, toPicture(event), media)
        // Kliknięcie bez przeciągnięcia nie kasuje ramki.
        onChange(largeEnough(drawn) ? drawn : current.before)
      }}
    >
      {scale > 0 && (
        <span
          className="draw-box"
          style={{ left: area.x + draft.x * scale, top: area.y + draft.y * scale, width: draft.w * scale, height: draft.h * scale }}
        />
      )}
    </div>
  )
}

interface ManualMaskPanelProps {
  media: FrameGeometry
  draft: Rect
  until: Until
  onUntilChange: (until: Until) => void
  onSubmit: () => void
  onCancel: () => void
  hintId: string
}

/** Ustawienia ręcznej maski pod odtwarzaczem: do kiedy śledzić obiekt, zapis i anulowanie. */
export function ManualMaskPanel({ media, draft, until, onUntilChange, onSubmit, onCancel, hintId }: ManualMaskPanelProps) {
  return (
    <section
      className="manual-panel"
      aria-labelledby="reczna-maska"
      onKeyDown={(event) => {
        if (event.key === 'Escape') onCancel()
      }}
    >
      <h2 id="reczna-maska">Nowa ręczna maska</h2>
      <p id={hintId} className="manual-hint">
        Zaznacz obszar, przeciągając myszą po obrazie. Strzałki przesuwają ramkę, Shift ze strzałkami zmienia jej
        rozmiar, Enter zapisuje maskę, Esc anuluje. Maska będzie śledzona od bieżącej klatki.
      </p>
      <p className="visually-hidden" aria-live="polite">
        {describeDraft(draft, media)}
      </p>
      <div className="manual-options">
        <RadioGroup
          legend="Śledź do"
          inline
          value={until.mode}
          options={[
            { value: 'koniec', label: 'Koniec materiału' },
            { value: 'chwila', label: 'Wybrana chwila' },
          ]}
          onValueChange={(mode) => onUntilChange({ ...until, mode, error: undefined })}
        />
        {until.mode === 'chwila' && (
          <TextField
            label="Śledź do chwili"
            value={until.text}
            error={until.error}
            spellCheck={false}
            className="timecode-field"
            onChange={(event) => onUntilChange({ ...until, text: event.target.value, error: undefined })}
          />
        )}
      </div>
      <div className="manual-actions">
        <Button variant="primary" onClick={onSubmit}>
          Zapisz maskę
        </Button>
        <Button onClick={onCancel}>Anuluj</Button>
      </div>
    </section>
  )
}
