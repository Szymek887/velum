import { useState, type FormEvent } from 'react'
import type { Media, Track } from '../../api/types'
import { Button } from '../../components/Button'
import { Dialog, DialogClose } from '../../components/Dialog'
import { TextField } from '../../components/Field'
import { formatTimecode, parseTimecode } from '../../format'
import { frameAt, lastFrame, timeOfFrame, type Clock } from './frameClock'
import { trackName } from './labels'

const FORMAT_ERROR = 'Wpisz czas jako gg:mm:ss:kk, np. 00:01:05:12.'

interface RangeEditorProps {
  track: Track
  media: Media
  clock: Clock
  /** Bieżąca klatka odtwarzacza. */
  frame: number
  onSave: (first: number, last: number) => void
  onClose: () => void
}

/** Zakres czasu maski (WF-25): kody czasowe albo bieżąca klatka odtwarzacza. */
export function RangeEditor({ track, media, clock, frame, onSave, onClose }: RangeEditorProps) {
  const timecode = (at: number) => formatTimecode(timeOfFrame(at, clock), media.fps)
  const [start, setStart] = useState(timecode(track.first_frame ?? 0))
  const [end, setEnd] = useState(timecode(track.last_frame ?? 0))
  const [errors, setErrors] = useState<{ start?: string; end?: string }>({})
  const final = lastFrame(clock, media.frame_count)

  const toFrame = (text: string) => {
    const ms = parseTimecode(text, media.fps)
    return ms === null ? null : frameAt(ms, clock)
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const first = toFrame(start)
    const last = toFrame(end)
    if (first === null || last === null) {
      setErrors({ start: first === null ? FORMAT_ERROR : undefined, end: first !== null && last === null ? FORMAT_ERROR : undefined })
      return
    }
    if (first > last) {
      setErrors({ start: 'Początek musi być przed końcem.' })
      return
    }
    if (last > final) {
      setErrors({ end: `Koniec nie może wykraczać poza nagranie (${timecode(final)}).` })
      return
    }
    onSave(first, last)
    onClose()
  }

  const name = trackName(track)
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title={`Zakres maski: ${name}`}
      description="Skrócenie usuwa ramki spoza zakresu. Wydłużenie uruchamia śledzenie obiektu w nowych klatkach."
    >
      <form className="range-form" onSubmit={submit} noValidate>
        <div className="range-field">
          <TextField label="Początek" value={start} onChange={(e) => setStart(e.target.value)} error={errors.start} className="timecode-field" spellCheck={false} />
          <Button variant="quiet" onClick={() => setStart(timecode(frame))}>
            Ustaw początek na bieżącej klatce
          </Button>
        </div>
        <div className="range-field">
          <TextField label="Koniec" value={end} onChange={(e) => setEnd(e.target.value)} error={errors.end} className="timecode-field" spellCheck={false} />
          <Button variant="quiet" onClick={() => setEnd(timecode(frame))}>
            Ustaw koniec na bieżącej klatce
          </Button>
        </div>
        <div className="dialog-footer">
          <DialogClose asChild>
            <Button>Anuluj</Button>
          </DialogClose>
          <Button variant="primary" type="submit">
            Zapisz zakres
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
