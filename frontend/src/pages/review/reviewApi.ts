import type { Review } from '../../api/types'

export const reviewKey = (jobId: string) => ['review', jobId] as const
export const framesKey = (jobId: string) => ['review', jobId, 'frames'] as const
export const boxesKey = (jobId: string) => ['review', jobId, 'boxes'] as const

/** Podgląd wyniku odpowiada bieżącemu stanowi korekt. */
export function resultFresh(review: Review) {
  return review.preview.result_version !== null && review.preview.result_version === review.preview.version
}

export function hasVideo(review: Review) {
  return review.media.video_codec !== 'brak'
}

/** Coś jeszcze się zmienia po stronie serwera: podgląd albo śledzenie ręcznej maski. */
export function settling(review: Review) {
  return (
    review.job.status === 'do_przegladu' &&
    (!review.preview.original || (!resultFresh(review) && !review.preview.error) || review.tracks.some((t) => t.tracking === 'w_toku'))
  )
}
