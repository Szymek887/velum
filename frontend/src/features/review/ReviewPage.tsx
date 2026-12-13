import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router'
import { jobs, review } from '../../api/endpoints'
import type { Analysis, Job } from '../../api/types'
import { formatDuration } from '../../format'
import { Alert, PageHeader, StatusBadge } from '../../ui/parts'
import { Spinner } from '../../ui/Spinner'
import { type ReviewModel, buildModel } from './analysisModel'
import type { ViewMode } from './MaskOverlay'
import { Player } from './Player'
import styles from './ReviewPage.module.css'
import { Timeline } from './Timeline'
import { useFrameClock } from './useFrameClock'

export const analysisKey = (jobId: string) => ['analysis', jobId] as const

/** Skróty nie działają w polach formularza, w oknach dialogowych ani (spacja) na przyciskach. */
function ignoresShortcut(target: EventTarget | null, key: string): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.closest('input, textarea, select, [contenteditable="true"], [role="dialog"], [role="alertdialog"]')) {
    return true
  }
  return key === ' ' && Boolean(target.closest('button, a, [role="tab"]'))
}

export default function ReviewPage() {
  const { jobId = '' } = useParams()
  const job = useQuery({ queryKey: ['job', jobId], queryFn: () => jobs.get(jobId) })
  const inReview = job.data?.status === 'do_przegladu'
  // Każdy odczyt analizy trafia do audytu, więc bez ponownego pobierania przy powrocie do karty.
  const analysis = useQuery({
    queryKey: analysisKey(jobId),
    queryFn: () => review.analysis(jobId),
    enabled: inReview,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  })

  if (job.isPending) return <Spinner label="Wczytywanie zadania" />
  if (job.isError) {
    return (
      <>
        <PageHeader title="Przegląd zadania" />
        <Alert tone="danger" title="Nie udało się wczytać zadania">
          {job.error.message}
        </Alert>
      </>
    )
  }
  if (!inReview) {
    return (
      <>
        <PageHeader title={job.data.source} description={<StatusBadge status={job.data.status} />} />
        <Alert tone="info" title="To zadanie nie czeka na przegląd">
          Przegląd jest dostępny tylko po zakończeniu analizy, przed zatwierdzeniem.{' '}
          <Link to="/zadania">Wróć do listy zadań</Link>.
        </Alert>
      </>
    )
  }
  if (analysis.isPending) return <Spinner label="Wczytywanie wyników analizy" />
  if (analysis.isError) {
    return (
      <>
        <PageHeader title={job.data.source} />
        <Alert tone="danger" title="Nie udało się wczytać wyników analizy">
          {analysis.error.message}
        </Alert>
      </>
    )
  }
  return <ReviewWorkspace job={job.data} analysis={analysis.data} />
}

function ReviewWorkspace({ job, analysis }: { job: Job; analysis: Analysis }) {
  const model: ReviewModel = useMemo(() => buildModel(analysis), [analysis])
  const [element, setElement] = useState<HTMLMediaElement | null>(null)
  const { time, seek } = useFrameClock(element, model.duration)
  const [mode, setMode] = useState<ViewMode>('oryginal')
  const [selectedId, setSelectedId] = useState<number | null>(null)

  const togglePlay = () => {
    if (!element) return
    if (element.paused) void element.play().catch(() => undefined)
    else element.pause()
  }
  const step = (frames: number) => {
    element?.pause()
    // Środek klatki: przeglądarka pokaże dokładnie tę klatkę, a nie poprzednią.
    const frame = Math.floor(time * model.fps + 1e-3) + frames
    seek((Math.max(0, frame) + 0.5) / model.fps)
  }
  const shift = (seconds: number) => seek(time + seconds)

  // Efekt bez zależności: przy każdym renderze nasłuch dostaje aktualne funkcje i czas.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || ignoresShortcut(e.target, e.key)) return
      switch (e.key) {
        case ' ':
          togglePlay()
          break
        case 'ArrowLeft':
          if (e.shiftKey) shift(-1)
          else step(-1)
          break
        case 'ArrowRight':
          if (e.shiftKey) shift(1)
          else step(1)
          break
        case 'm':
        case 'M':
          setMode((m) => (m === 'oryginal' ? 'podglad' : 'oryginal'))
          break
        default:
          return
      }
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  return (
    <div className={styles.page}>
      <PageHeader
        title={job.source}
        description={
          <span className={styles.meta}>
            <StatusBadge status={job.status} />
            <span>{formatDuration(model.duration)}</span>
          </span>
        }
      />
      <div className={styles.workspace}>
        <div className={styles.main}>
          <Player
            src={review.originalUrl(job.id)}
            media={analysis.media}
            model={model}
            time={time}
            mode={mode}
            maskStyle={job.mask_style}
            selectedId={selectedId}
            element={element}
            onElement={setElement}
            onModeChange={setMode}
            onStep={step}
            onTogglePlay={togglePlay}
          />
          <Timeline model={model} time={time} selectedId={selectedId} onSeek={seek} onSelect={setSelectedId} />
        </div>
      </div>
    </div>
  )
}
