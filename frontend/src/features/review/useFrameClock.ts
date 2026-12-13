import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * Bieżący czas odtwarzacza odświeżany co klatkę podczas odtwarzania
 * (``requestVideoFrameCallback``, a bez niego ``requestAnimationFrame``) i po każdym przewinięciu.
 * ``seek`` ustawia czas od razu, nie czekając na zdarzenie ``seeked``.
 */
export function useFrameClock(media: HTMLMediaElement | null, duration: number) {
  const [time, setTime] = useState(0)
  const mediaRef = useRef(media)
  useEffect(() => {
    mediaRef.current = media
  }, [media])

  useEffect(() => {
    if (!media) return
    const video =
      media instanceof HTMLVideoElement && typeof media.requestVideoFrameCallback === 'function' ? media : null
    let handle: number | null = null
    const update = () => setTime(media.currentTime)
    const cancel = () => {
      if (handle === null) return
      if (video) video.cancelVideoFrameCallback(handle)
      else cancelAnimationFrame(handle)
      handle = null
    }
    const loop = () => {
      update()
      handle = video ? video.requestVideoFrameCallback(loop) : requestAnimationFrame(loop)
    }
    const start = () => {
      cancel()
      loop()
    }
    const stop = () => {
      cancel()
      update()
    }
    media.addEventListener('play', start)
    media.addEventListener('pause', stop)
    media.addEventListener('ended', stop)
    media.addEventListener('seeked', update)
    media.addEventListener('loadedmetadata', update)
    if (!media.paused) start()
    return () => {
      cancel()
      media.removeEventListener('play', start)
      media.removeEventListener('pause', stop)
      media.removeEventListener('ended', stop)
      media.removeEventListener('seeked', update)
      media.removeEventListener('loadedmetadata', update)
    }
  }, [media])

  const seek = useCallback(
    (seconds: number) => {
      const t = Math.min(Math.max(0, seconds), Math.max(0, duration))
      if (mediaRef.current) mediaRef.current.currentTime = t
      setTime(t)
    },
    [duration],
  )

  return { time, seek }
}
