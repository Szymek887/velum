import * as ToggleGroup from '@radix-ui/react-toggle-group'
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode, type Ref } from 'react'
import type { Review, Track } from '../../api/types'
import { Timecode } from '../../components/Timecode'
import { plural } from '../../format'
import { frameAt, lastFrame, timeOfFrame, type Clock } from './frameClock'
import { MaskOverlay, type OverlayMode } from './MaskOverlay'
import { hasVideo, resultFresh } from './reviewApi'
import type { FrameBox } from './useBoxes'

export type Mode = 'oryginal' | 'wynik'

export interface Position {
  ms: number
  frame: number
}

export interface PlayerHandle {
  seekFrame: (frame: number) => void
  seekMs: (ms: number) => void
  pause: () => void
}

interface PlayerProps {
  jobId: string
  review: Review
  mode: Mode
  onModeChange: (mode: Mode) => void
  clock: Clock
  position: Position
  onPosition: (position: Position) => void
  boxes: FrameBox[]
  tracks: Map<number, Track>
  selected?: number | null
  /** Warstwa nad obrazem (np. rysowanie ręcznej maski). */
  children?: ReactNode
  ref?: Ref<PlayerHandle>
}

/** Pół milisekundy w głąb klatki: odtwarzacz pokazuje ją, a nie poprzednią. */
const INTO_FRAME_S = 0.001

function describe(boxes: FrameBox[], tracks: Map<number, Track>) {
  let masked = 0
  let open = 0
  for (const { trackId } of boxes) {
    const track = tracks.get(trackId)
    if (!track) continue
    if (track.enabled) masked += 1
    else open += 1
  }
  if (masked === 0 && open === 0) return 'W tej klatce nie ma wykrytych obiektów.'
  const parts = [plural(masked, ['maska', 'maski', 'masek'])]
  if (open) parts.push(plural(open, ['obiekt bez maski', 'obiekty bez maski', 'obiektów bez maski']))
  return `W tej klatce: ${parts.join(', ')}.`
}

/** Odtwarzacz podglądu z przełącznikiem „Oryginał / Wynik” i nakładką masek (WF-24, NF-18). */
export function Player({ jobId, review, mode, onModeChange, clock, position, onPosition, boxes, tracks, selected, children, ref }: PlayerProps) {
  const video = useRef<HTMLVideoElement>(null)
  const [playing, setPlaying] = useState(false)
  // Plik, którego przeglądarka nie zdekodowała (np. brak kodeka H.264).
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  // Ostatnia pozycja i stan odtwarzania: przenoszone na nowy plik przy przełączeniu widoku.
  const last = useRef({ ms: 0, playing: false })
  const restoring = useRef(false)
  const latest = useRef({ clock, onPosition })
  useLayoutEffect(() => {
    latest.current = { clock, onPosition }
  })

  const fresh = resultFresh(review)
  const original = `/api/jobs/${jobId}/preview/original`
  const src = !review.preview.original ? null : mode === 'wynik' && fresh ? `/api/jobs/${jobId}/preview/result?v=${review.preview.result_version}` : original
  const overlay: OverlayMode = !hasVideo(review) ? 'none' : mode === 'oryginal' ? 'outline' : fresh ? 'none' : 'fill'
  const duration = review.media.duration_ms
  const end = lastFrame(clock, review.media.frame_count)

  useEffect(() => {
    const element = video.current
    if (!element) return
    // Po przełączeniu widoku nowy plik zaczyna od zera: do wczytania metadanych pozycja i stan
    // odtwarzania czekają na przeniesienie. Przy pierwszym pliku nie ma czego przenosić.
    restoring.current = last.current.ms > 0 || last.current.playing
    let raf = 0
    const report = () => {
      if (restoring.current) return
      const ms = element.currentTime * 1000
      last.current.ms = ms
      latest.current.onPosition({ ms, frame: frameAt(ms, latest.current.clock) })
    }
    const loop = () => {
      report()
      if (!element.paused) raf = requestAnimationFrame(loop)
    }
    const onPlay = () => {
      last.current.playing = true
      setPlaying(true)
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(loop)
    }
    const onPause = () => {
      if (restoring.current) return
      last.current.playing = false
      setPlaying(false)
      report()
    }
    const onReady = () => {
      if (!restoring.current) return
      restoring.current = false
      element.currentTime = last.current.ms / 1000
      if (last.current.playing) void element.play()
      report()
    }
    element.addEventListener('timeupdate', report)
    element.addEventListener('seeked', report)
    element.addEventListener('play', onPlay)
    element.addEventListener('pause', onPause)
    element.addEventListener('ended', onPause)
    element.addEventListener('loadedmetadata', onReady)
    return () => {
      cancelAnimationFrame(raf)
      element.removeEventListener('timeupdate', report)
      element.removeEventListener('seeked', report)
      element.removeEventListener('play', onPlay)
      element.removeEventListener('pause', onPause)
      element.removeEventListener('ended', onPause)
      element.removeEventListener('loadedmetadata', onReady)
    }
  }, [src])

  const seekMs = (ms: number) => {
    const element = video.current
    const target = Math.max(0, Math.min(ms, duration))
    last.current.ms = target
    // Pozycja od razu, nie dopiero po zdarzeniu `seeked`: kolejne naciśnięcie klawisza liczy od celu.
    onPosition({ ms: target, frame: frameAt(target, clock) })
    if (!element) return
    restoring.current = false
    element.currentTime = target / 1000
  }
  const seekFrame = (frame: number) => seekMs(timeOfFrame(Math.max(0, Math.min(frame, end)), clock) + INTO_FRAME_S * 1000)
  const toggle = () => {
    const element = video.current
    if (!element) return
    if (element.paused) void element.play()
    else element.pause()
  }
  const pause = () => video.current?.pause()

  useImperativeHandle(ref, () => ({ seekFrame, seekMs, pause }))

  const step = (frames: number) => {
    pause()
    if (hasVideo(review)) seekFrame(position.frame + frames)
    else seekMs(position.ms + frames * 40)
  }
  const jump = (seconds: number) => {
    pause()
    if (hasVideo(review)) seekFrame(frameAt(position.ms + seconds * 1000, clock))
    else seekMs(position.ms + seconds * 1000)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement
    if (target.closest('input, textarea, select, [role="radiogroup"], [data-own-keys]')) return
    const self = target === event.currentTarget
    if (event.key === ' ' && self) {
      event.preventDefault()
      toggle()
    } else if ((event.key === 'ArrowRight' || event.key === 'ArrowLeft') && (self || target.tagName === 'BUTTON')) {
      event.preventDefault()
      const direction = event.key === 'ArrowRight' ? 1 : -1
      if (event.shiftKey) jump(direction)
      else step(direction)
    } else if (event.key === 'o' || event.key === 'O') {
      onModeChange('oryginal')
    } else if (event.key === 'w' || event.key === 'W') {
      onModeChange('wynik')
    }
  }

  return (
    <div
      className="player on-stol"
      role="group"
      aria-label="Odtwarzacz"
      tabIndex={0}
      aria-keyshortcuts="Space ArrowLeft ArrowRight Shift+ArrowLeft Shift+ArrowRight O W"
      onKeyDown={onKeyDown}
    >
      <div className="player-stage">
        {src ? (
          <>
            <video key={src} ref={video} src={src} className="player-video" preload="auto" playsInline onError={() => setFailedSrc(src)} />
            {hasVideo(review) && (
              <MaskOverlay media={review.media} boxes={boxes} tracks={tracks} mode={overlay} selected={selected} />
            )}
            {!hasVideo(review) && <p className="player-audio">Nagranie bez obrazu</p>}
            {failedSrc === src && (
              <p className="player-wait" role="alert">
                Przeglądarka nie odtworzyła podglądu. Odśwież stronę albo użyj Chrome, Edge lub Firefoksa.
              </p>
            )}
            {children}
          </>
        ) : (
          <p className="player-wait" role="status">
            {review.preview.error ?? 'Podgląd jest przygotowywany. Odświeży się sam.'}
          </p>
        )}
      </div>
      {src && mode === 'wynik' && !fresh && hasVideo(review) && (
        <p className="player-note" role="status">
          Podgląd wyniku jest odświeżany. Maski są dorysowane na oryginale.
        </p>
      )}
      {src && mode === 'wynik' && !review.preview.audio_processed && review.segments.length > 0 && (
        <p className="player-note">Podgląd wyniku nie zawiera jeszcze zmian dźwięku.</p>
      )}
      <div className="player-controls">
        <button type="button" className="player-button" onClick={toggle} disabled={!src} aria-label={playing ? 'Zatrzymaj' : 'Odtwórz'}>
          <span aria-hidden="true">{playing ? '❚❚' : '▶'}</span>
        </button>
        <button type="button" className="player-button" onClick={() => step(-1)} disabled={!src} aria-label="Poprzednia klatka">
          <span aria-hidden="true">◀︎❘</span>
        </button>
        <button type="button" className="player-button" onClick={() => step(1)} disabled={!src} aria-label="Następna klatka">
          <span aria-hidden="true">❘▶︎</span>
        </button>
        <span className="player-time">
          <Timecode ms={position.ms} fps={review.media.fps} /> <span className="player-duration">/ <Timecode ms={duration} fps={review.media.fps} /></span>
        </span>
        {hasVideo(review) && <span className="player-frame">klatka {position.frame}</span>}
        <ToggleGroup.Root
          type="single"
          className="mode-toggle"
          aria-label="Widok"
          value={mode}
          onValueChange={(value) => {
            if (value) onModeChange(value as Mode)
          }}
        >
          <ToggleGroup.Item value="oryginal" className="mode-item">
            Oryginał
          </ToggleGroup.Item>
          <ToggleGroup.Item value="wynik" className="mode-item">
            Wynik
          </ToggleGroup.Item>
        </ToggleGroup.Root>
      </div>
      {hasVideo(review) && (
        <p className="visually-hidden" aria-live={playing ? 'off' : 'polite'}>
          {describe(boxes, tracks)}
        </p>
      )}
    </div>
  )
}
