import { ChevronLeft, ChevronRight, Pause, Play } from 'lucide-react'
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react'
import type { MaskStyle, MediaInfo } from '../../api/types'
import { formatTimecode } from '../../format'
import { Button } from '../../ui/Button'
import { Alert } from '../../ui/parts'
import { type ReviewModel, isCut } from './analysisModel'
import { MaskOverlay, type ViewMode } from './MaskOverlay'
import { displaySize } from './maskGeometry'
import styles from './Player.module.css'

const CODEC_TYPES: Record<string, string> = {
  h264: 'video/mp4; codecs="avc1.640028"',
  h265: 'video/mp4; codecs="hvc1.1.6.L93.B0"',
}

const CODEC_NAMES: Record<string, string> = { h264: 'H.264', h265: 'H.265 (HEVC)' }

/** D1 (a): podgląd tylko w przeglądarce, która deklaruje obsługę kodeka materiału. */
function canPlayCodec(media: MediaInfo): boolean {
  if (media.video_codec === 'brak') return true
  const type = CODEC_TYPES[media.video_codec]
  return Boolean(type && document.createElement('video').canPlayType(type))
}

interface Props {
  src: string
  media: MediaInfo
  model: ReviewModel
  time: number
  mode: ViewMode
  maskStyle: MaskStyle
  selectedId: number | null
  element: HTMLMediaElement | null
  onElement: (el: HTMLMediaElement | null) => void
  onModeChange: (mode: ViewMode) => void
  onStep: (frames: number) => void
  onTogglePlay: () => void
  /** Dodatkowa warstwa nad obrazem, np. rysowanie ręcznej maski. */
  children?: ReactNode
}

export function Player({
  src,
  media,
  model,
  time,
  mode,
  maskStyle,
  selectedId,
  element,
  onElement,
  onModeChange,
  onStep,
  onTogglePlay,
  children,
}: Props) {
  const [playing, setPlaying] = useState(false)
  const [failed, setFailed] = useState(false)
  const supported = canPlayCodec(media)

  useEffect(() => {
    if (!element) return
    const on = () => setPlaying(true)
    const off = () => setPlaying(false)
    element.addEventListener('play', on)
    element.addEventListener('pause', off)
    element.addEventListener('ended', off)
    return () => {
      element.removeEventListener('play', on)
      element.removeEventListener('pause', off)
      element.removeEventListener('ended', off)
    }
  }, [element])

  // W podglądzie wycięte fragmenty dźwięku są wyciszane (bip i cisza słychać dopiero w wyniku).
  const muted = mode === 'podglad' && isCut(model.cuts, time)
  const mediaRef = useRef<HTMLMediaElement | null>(null)
  const attach = useCallback(
    (el: HTMLMediaElement | null) => {
      mediaRef.current = el
      onElement(el)
    },
    [onElement],
  )
  useEffect(() => {
    if (mediaRef.current) mediaRef.current.muted = muted
  }, [element, muted])

  const [dw, dh] = model.hasVideo ? displaySize(model.width, model.height, model.rotation) : [16, 9]
  const video = model.hasVideo && element instanceof HTMLVideoElement ? element : null

  return (
    <section className={styles.player} aria-label="Odtwarzacz">
      {!supported ? (
        <Alert tone="warning" title="Ta przeglądarka nie odtworzy materiału">
          Materiał jest zapisany w kodeku {CODEC_NAMES[media.video_codec] ?? media.video_codec}. Otwórz przegląd w
          przeglądarce, która go obsługuje (np. Chrome, Edge lub Safari z obsługą HEVC). Oś czasu, lista obiektów i
          transkrypcja działają bez odtwarzacza.
        </Alert>
      ) : failed ? (
        <Alert tone="danger" title="Nie udało się wczytać materiału">
          Odśwież stronę. Jeśli błąd się powtarza, materiał mógł zostać usunięty po upływie retencji.
        </Alert>
      ) : model.hasVideo ? (
        <div className={styles.stage} style={{ aspectRatio: `${dw} / ${dh}` }}>
          <video
            ref={attach}
            className={styles.video}
            src={src}
            preload="auto"
            playsInline
            onError={() => setFailed(true)}
            aria-label="Materiał źródłowy"
          />
          <MaskOverlay
            video={video}
            model={model}
            time={time}
            mode={mode}
            maskStyle={maskStyle}
            selectedId={selectedId}
          />
          {children}
        </div>
      ) : (
        <div className={styles.audioStage}>
          <audio ref={attach} src={src} preload="auto" onError={() => setFailed(true)} />
          <p>Materiał dźwiękowy — maski obrazu nie dotyczą tego pliku.</p>
        </div>
      )}

      <div className={styles.controls}>
        <div className={styles.transport}>
          <Button variant="ghost" onClick={() => onStep(-1)} aria-label="Klatka wstecz" disabled={!supported}>
            <ChevronLeft aria-hidden="true" size={18} />
          </Button>
          <Button variant="secondary" onClick={onTogglePlay} disabled={!supported || failed}>
            {playing ? <Pause aria-hidden="true" size={18} /> : <Play aria-hidden="true" size={18} />}
            {playing ? 'Pauza' : 'Odtwórz'}
          </Button>
          <Button variant="ghost" onClick={() => onStep(1)} aria-label="Klatka naprzód" disabled={!supported}>
            <ChevronRight aria-hidden="true" size={18} />
          </Button>
          <span className={`${styles.time} tabular`} data-testid="czas">
            <span className="visually-hidden">Czas: </span>
            {formatTimecode(time)} / {formatTimecode(model.duration)}
          </span>
        </div>
        <div className={styles.modes} role="group" aria-label="Widok">
          <Button
            variant={mode === 'oryginal' ? 'primary' : 'secondary'}
            aria-pressed={mode === 'oryginal'}
            onClick={() => onModeChange('oryginal')}
          >
            Oryginał
          </Button>
          <Button
            variant={mode === 'podglad' ? 'primary' : 'secondary'}
            aria-pressed={mode === 'podglad'}
            onClick={() => onModeChange('podglad')}
          >
            Podgląd wyniku
          </Button>
        </div>
      </div>
      <p className={styles.hint}>
        {mode === 'podglad'
          ? 'Podgląd jest przybliżony: wycięte fragmenty dźwięku są wyciszone, zmiana głosu będzie słyszalna dopiero w wyniku.'
          : 'Obrysy pokazują wykryte obiekty; linia przerywana oznacza maskę wyłączoną.'}{' '}
        Skróty: spacja — odtwórz/pauza, ← → — klatka, Shift + ← → — sekunda, M — oryginał/podgląd.
      </p>
    </section>
  )
}
