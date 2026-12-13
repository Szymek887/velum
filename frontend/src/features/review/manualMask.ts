/** Szkic ręcznej maski: zakres czasu i prostokąty w pikselach zdekodowanej klatki. */

import type { ManualTrackCreate, Rect } from '../../api/types'
import type { ReviewModel } from './analysisModel'
import { frameAt } from './maskGeometry'

export type DraftTarget = 'box' | 'end_box'

export interface MaskDraft {
  start: number
  end: number
  box: Rect | null
  endBox: Rect | null
  moving: boolean
  target: DraftTarget
}

export function newDraft(time: number, duration: number): MaskDraft {
  return { start: time, end: Math.min(duration, time + 2), box: null, endBox: null, moving: false, target: 'box' }
}

/** Błędy szkicu (po polsku) albo treść żądania ``POST /tracks``. */
export function draftToRequest(draft: MaskDraft, model: ReviewModel): { errors: string[]; body?: ManualTrackCreate } {
  const errors: string[] = []
  const startFrame = frameAt(draft.start, model.fps)
  const endFrame = Math.min(frameAt(draft.end, model.fps), model.frameCount - 1)
  if (!(draft.end >= draft.start)) errors.push('Koniec maski nie może być wcześniej niż początek.')
  const check = (rect: Rect | null, name: string) => {
    if (!rect) return errors.push(`Zaznacz ${name} myszą albo wpisz współrzędne.`)
    if (rect.w < 2 || rect.h < 2) return errors.push(`${capital(name)} ma mniej niż 2 piksele.`)
    if (rect.x < 0 || rect.y < 0 || rect.x + rect.w > model.width || rect.y + rect.h > model.height) {
      errors.push(`${capital(name)} wychodzi poza kadr ${model.width}×${model.height}.`)
    }
  }
  check(draft.box, 'prostokąt początkowy')
  if (draft.moving) check(draft.endBox, 'prostokąt końcowy')
  if (errors.length) return { errors }
  return {
    errors,
    body: { start_frame: startFrame, end_frame: endFrame, box: draft.box!, end_box: draft.moving ? draft.endBox : null },
  }
}

const capital = (s: string) => s[0].toUpperCase() + s.slice(1)
