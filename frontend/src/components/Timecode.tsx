import { formatTimecode } from '../format'

interface TimecodeProps {
  ms: number
  fps?: readonly [number, number] | null
  className?: string
}

/** Kod czasowy krojem o stałej szerokości, żeby cyfry nie skakały w trakcie odtwarzania. */
export function Timecode({ ms, fps, className }: TimecodeProps) {
  return <span className={['timecode', className].filter(Boolean).join(' ')}>{formatTimecode(ms, fps)}</span>
}
