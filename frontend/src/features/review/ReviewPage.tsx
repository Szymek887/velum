import * as Tabs from '@radix-ui/react-tabs'
import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router'
import { jobs, review } from '../../api/endpoints'
import type { Analysis, Job } from '../../api/types'
import { formatDuration, plural } from '../../format'
import { Button } from '../../ui/Button'
import { Alert, PageHeader, StatusBadge } from '../../ui/parts'
import { Spinner } from '../../ui/Spinner'
import { type ReviewModel, analysisKey, buildModel } from './analysisModel'
import type { ViewMode } from './MaskOverlay'
import { useAuth } from '../auth/AuthProvider'
import { ManualMaskForm, ManualMaskLayer } from './ManualMaskTool'
import { type MaskDraft, newDraft } from './manualMask'
import { ObjectsPanel } from './ObjectsPanel'
import { Player } from './Player'
import { ReviewActions } from './ReviewActions'
import styles from './ReviewPage.module.css'
import panels from './ReviewPanels.module.css'
import { Timeline } from './Timeline'
import { TranscriptPanel } from './TranscriptPanel'
import { useCorrections } from './useCorrections'
import { useFrameClock } from './useFrameClock'

/**
 * Skróty nie działają w polach formularza, na liście kart (strzałki przełączają karty),
 * w oknach dialogowych ani (spacja) na przyciskach i odnośnikach.
 */
function ignoresShortcut(target: EventTarget | null, key: string): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (
    target.closest(
      'input, textarea, select, [contenteditable="true"], [role="tablist"], [role="dialog"], [role="alertdialog"]',
    )
  ) {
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
  const [draft, setDraft] = useState<MaskDraft | null>(null)
  const { user } = useAuth()
  const canEdit = user?.role === 'redaktor'
  const corrections = useCorrections(job.id)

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
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || ignoresShortcut(e.target, e.key)) return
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

  const masked = model.tracks.filter((t) => t.track.enabled).length
  const summary = [
    model.hasVideo ? `Maskowane obiekty: ${masked} z ${model.tracks.length}.` : null,
    model.segments.length ? `Wycięte fragmenty dźwięku: ${model.cuts.length}.` : null,
  ]
    .filter(Boolean)
    .join(' ')
  const tabs = [
    ...(model.hasVideo ? [{ value: 'obiekty', label: `Obiekty (${model.tracks.length})` }] : []),
    { value: 'transkrypcja', label: 'Transkrypcja' },
  ]

  return (
    <div className={styles.page}>
      <PageHeader
        title={job.source}
        description={
          <span className={styles.meta}>
            <StatusBadge status={job.status} />
            <span>{formatDuration(model.duration)}</span>
            {model.hasVideo ? (
              <span>
                {model.tracks.length} {plural(model.tracks.length, 'obiekt', 'obiekty', 'obiektów')}
              </span>
            ) : null}
          </span>
        }
      />
      <div className={styles.workspace} data-with-side>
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
          >
            {draft ? (
              <ManualMaskLayer
                model={model}
                draft={draft}
                onDraw={(target, rect) => setDraft({ ...draft, [target === 'box' ? 'box' : 'endBox']: rect })}
              />
            ) : null}
          </Player>
          {draft ? (
            <ManualMaskForm
              model={model}
              time={time}
              draft={draft}
              onChange={setDraft}
              pending={corrections.addTrack.isPending}
              onCancel={() => setDraft(null)}
              onSubmit={(body) =>
                corrections.addTrack.mutate(body, {
                  onSuccess: (track) => {
                    setDraft(null)
                    setSelectedId(track.id)
                  },
                })
              }
            />
          ) : null}
          <Timeline model={model} time={time} selectedId={selectedId} onSeek={seek} onSelect={setSelectedId} />
          {canEdit ? (
            <ReviewActions job={job} summary={summary} />
          ) : (
            <Alert tone="info" title="Podgląd tylko do odczytu">
              Korekty, zatwierdzenie i odrzucenie wykonuje redaktor.
            </Alert>
          )}
        </div>
        <Tabs.Root className={panels.side} defaultValue={tabs[0].value}>
          <Tabs.List className={panels.tabList} aria-label="Wyniki analizy">
            {tabs.map((t) => (
              <Tabs.Trigger key={t.value} value={t.value} className={panels.tab}>
                {t.label}
              </Tabs.Trigger>
            ))}
          </Tabs.List>
          {model.hasVideo ? (
            <Tabs.Content value="obiekty" className={panels.tabPanel}>
              {canEdit && !draft ? (
                <Button
                  variant="secondary"
                  onClick={() => {
                    element?.pause()
                    setMode('oryginal')
                    setDraft(newDraft(time, model.duration))
                  }}
                >
                  <Plus aria-hidden="true" size={16} /> Dodaj maskę ręczną
                </Button>
              ) : null}
              <ObjectsPanel
                model={model}
                canEdit={canEdit}
                corrections={corrections}
                selectedId={selectedId}
                onSelect={setSelectedId}
                onSeek={seek}
              />
            </Tabs.Content>
          ) : null}
          <Tabs.Content value="transkrypcja" className={panels.tabPanel}>
            <TranscriptPanel model={model} time={time} canEdit={canEdit} corrections={corrections} onSeek={seek} />
          </Tabs.Content>
        </Tabs.Root>
      </div>
    </div>
  )
}
