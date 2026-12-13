import { type FormEvent, type PointerEvent, type RefObject, useEffect, useRef, useState } from 'react'
import type { ManualTrackCreate, Rect } from '../../api/types'
import { formatTimecode } from '../../format'
import { Button } from '../../ui/Button'
import { CheckboxField, RadioGroup, TextField } from '../../ui/fields'
import type { ReviewModel } from './analysisModel'
import { type DraftTarget, type MaskDraft, draftToRequest } from './manualMask'
import { displaySize, fitContain, rotateCorners, screenToFrame, toScreen } from './maskGeometry'
import styles from './ReviewPanels.module.css'

function useSize(ref: RefObject<HTMLElement | null>) {
  const [size, setSize] = useState<[number, number]>([0, 0])
  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => setSize([entry.contentRect.width, entry.contentRect.height]))
    observer.observe(el)
    return () => observer.disconnect()
  }, [ref])
  return size
}

/**
 * Warstwa nad obrazem do zaznaczania prostokąta myszą lub dotykiem. Punkty ekranu są
 * przeliczane na piksele zdekodowanej klatki (z uwzględnieniem obrotu), jak ramki z detektorów.
 */
export function ManualMaskLayer({
  model,
  draft,
  onDraw,
}: {
  model: ReviewModel
  draft: MaskDraft
  onDraw: (target: DraftTarget, rect: Rect) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const size = useSize(ref)
  const [drag, setDrag] = useState<{ from: [number, number]; to: [number, number] } | null>(null)
  const [dw, dh] = displaySize(model.width, model.height, model.rotation)

  const toFrame = (e: PointerEvent<HTMLDivElement>): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect()
    const fit = fitContain(dw, dh, r.width, r.height)
    return screenToFrame(e.clientX - r.left, e.clientY - r.top, fit, model.width, model.height, model.rotation)
  }
  const rectOf = (a: [number, number], b: [number, number]): Rect => ({
    x: Math.min(a[0], b[0]),
    y: Math.min(a[1], b[1]),
    w: Math.abs(a[0] - b[0]),
    h: Math.abs(a[1] - b[1]),
  })

  const shown = (rect: Rect | null) => {
    if (!rect || !size[0]) return null
    const fit = fitContain(dw, dh, size[0], size[1])
    const c = rotateCorners([rect.x, rect.y, rect.x + rect.w, rect.y + rect.h], model.width, model.height, model.rotation)
    const r = toScreen(c, fit)
    return { left: r.x, top: r.y, width: r.w, height: r.h }
  }
  const live = drag ? rectOf(drag.from, drag.to) : null
  const start = draft.target === 'box' && live ? live : draft.box
  const end = draft.target === 'end_box' && live ? live : draft.endBox

  return (
    <div
      ref={ref}
      className={styles.drawLayer}
      data-testid="warstwa-maski"
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture?.(e.pointerId)
        const p = toFrame(e)
        setDrag({ from: p, to: p })
      }}
      onPointerMove={(e) => drag && setDrag({ ...drag, to: toFrame(e) })}
      onPointerUp={(e) => {
        if (!drag) return
        onDraw(draft.target, rectOf(drag.from, toFrame(e)))
        setDrag(null)
      }}
      onPointerCancel={() => setDrag(null)}
    >
      {shown(start) && <span className={styles.draftBox} style={shown(start)!} aria-hidden="true" />}
      {draft.moving && shown(end) && (
        <span className={`${styles.draftBox} ${styles.draftEnd}`} style={shown(end)!} aria-hidden="true" />
      )}
    </div>
  )
}

function RectFields({
  legend,
  rect,
  onChange,
}: {
  legend: string
  rect: Rect | null
  onChange: (rect: Rect) => void
}) {
  const value = rect ?? { x: 0, y: 0, w: 0, h: 0 }
  const field = (key: keyof Rect, label: string) => (
    <TextField
      label={label}
      type="number"
      inputMode="numeric"
      min={0}
      value={rect ? String(value[key]) : ''}
      onChange={(e) => onChange({ ...value, [key]: Math.max(0, Math.round(Number(e.target.value) || 0)) })}
    />
  )
  return (
    <fieldset className={styles.fieldset}>
      <legend>{legend}</legend>
      <div className={styles.grid4}>
        {field('x', 'X')}
        {field('y', 'Y')}
        {field('w', 'Szerokość')}
        {field('h', 'Wysokość')}
      </div>
    </fieldset>
  )
}

/** Formularz ręcznej maski: zakres czasu i prostokąt (myszą na obrazie albo z klawiatury). */
export function ManualMaskForm({
  model,
  time,
  draft,
  onChange,
  onSubmit,
  onCancel,
  pending,
}: {
  model: ReviewModel
  time: number
  draft: MaskDraft
  onChange: (draft: MaskDraft) => void
  onSubmit: (body: ManualTrackCreate) => void
  onCancel: () => void
  pending: boolean
}) {
  const [errors, setErrors] = useState<string[]>([])
  const set = (patch: Partial<MaskDraft>) => onChange({ ...draft, ...patch })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const result = draftToRequest(draft, model)
    setErrors(result.errors)
    if (result.body) onSubmit(result.body)
  }

  const seconds = (label: string, key: 'start' | 'end') => (
    <div className={styles.timeField}>
      <TextField
        label={label}
        type="number"
        step={0.1}
        min={0}
        max={model.duration}
        hint={formatTimecode(draft[key])}
        value={String(Number(draft[key].toFixed(2)))}
        onChange={(e) => set({ [key]: Math.min(model.duration, Math.max(0, Number(e.target.value) || 0)) })}
      />
      <Button variant="ghost" onClick={() => set({ [key]: time })}>
        Bieżący czas{' '}
        <span className="visually-hidden">jako {label.toLowerCase()}</span>
      </Button>
    </div>
  )

  return (
    <form className={styles.maskForm} onSubmit={submit} aria-label="Maska ręczna" noValidate>
      <p className={styles.notice}>
        Zaznacz obszar na obrazie myszą albo wpisz współrzędne w pikselach klatki ({model.width}×{model.height}).
      </p>
      <div className={styles.grid2}>
        {seconds('Od (s)', 'start')}
        {seconds('Do (s)', 'end')}
      </div>
      <CheckboxField
        label="Obiekt się przesuwa (inna pozycja na końcu)"
        hint="Maska przejdzie płynnie od prostokąta początkowego do końcowego."
        checked={draft.moving}
        onChange={(e) => set({ moving: e.target.checked, target: e.target.checked ? draft.target : 'box' })}
      />
      {draft.moving && (
        <RadioGroup
          legend="Mysz zaznacza"
          name="cel-maski"
          inline
          value={draft.target}
          onChange={(target) => set({ target })}
          options={[
            { value: 'box', label: 'Początek' },
            { value: 'end_box', label: 'Koniec' },
          ]}
        />
      )}
      <RectFields legend="Prostokąt początkowy" rect={draft.box} onChange={(box) => set({ box })} />
      {draft.moving && <RectFields legend="Prostokąt końcowy" rect={draft.endBox} onChange={(endBox) => set({ endBox })} />}
      {errors.length > 0 && (
        <ul className={styles.errors} role="alert">
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}
      <div className={styles.formActions}>
        <Button variant="secondary" onClick={onCancel}>
          Anuluj
        </Button>
        <Button type="submit" variant="primary" loading={pending}>
          Dodaj maskę
        </Button>
      </div>
    </form>
  )
}
