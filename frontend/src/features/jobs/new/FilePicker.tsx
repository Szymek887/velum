import { FileAudio, Film, Upload, X } from 'lucide-react'
import type { DragEvent } from 'react'
import { useId, useState } from 'react'
import { formatBytes, formatDuration } from '../../../format'
import { Button } from '../../../ui/Button'
import { ProgressBar } from '../../../ui/parts'
import styles from './NewJobPage.module.css'
import type { UploadEntry } from './useUploadQueue'
import { MAX_FILES, isAudio } from './useUploadQueue'

const STATUS_TEXT: Record<UploadEntry['status'], string> = {
  queued: 'Czeka na wysłanie',
  uploading: 'Wysyłanie',
  ready: 'Sprawdzony',
  rejected: 'Odrzucony',
  cancelled: 'Anulowany',
}

function mediaSummary(entry: UploadEntry): string {
  const m = entry.media
  if (!m) return formatBytes(entry.file.size)
  const parts = [m.container.toUpperCase()]
  if (m.width && m.height) parts.push(`${m.width}×${m.height}`)
  parts.push(formatDuration(m.duration_s))
  return parts.join(' · ')
}

export interface FilePickerProps {
  entries: UploadEntry[]
  onAdd: (files: File[]) => void
  onCancel: (key: number) => void
  onRemove: (key: number) => void
  /** Błąd utworzenia zadania z tego pliku (odpowiedź partii). */
  jobErrors: Record<string, string>
}

export function FilePicker({ entries, onAdd, onCancel, onRemove, jobErrors }: FilePickerProps) {
  const inputId = useId()
  const [dragging, setDragging] = useState(false)

  const onDrop = (event: DragEvent) => {
    event.preventDefault()
    setDragging(false)
    onAdd(Array.from(event.dataTransfer.files))
  }

  return (
    <div className={styles.picker}>
      <div
        className={`${styles.drop} ${dragging ? styles.dragging : ''}`}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <Upload size={28} aria-hidden="true" />
        <p>
          <strong>Przeciągnij pliki tutaj</strong> albo
        </p>
        <label htmlFor={inputId} className={styles.browse}>
          Wybierz pliki z dysku
        </label>
        <input
          id={inputId}
          className="visually-hidden"
          type="file"
          multiple
          accept=".mp4,.mov,.mp3,video/mp4,video/quicktime,audio/mpeg"
          onChange={(e) => {
            onAdd(Array.from(e.target.files ?? []))
            e.target.value = ''
          }}
        />
        <p className={styles.dropHint}>
          MP4 lub MOV (H.264/H.265, AAC) albo MP3 · do 30 min · od 1280×720 do 3840×2160 · najwyżej {MAX_FILES} plików
        </p>
      </div>

      {entries.length ? (
        <ul className={styles.fileList} aria-label="Wybrane pliki">
          {entries.map((entry) => {
            const Icon = isAudio(entry) ? FileAudio : Film
            const error = entry.error ?? (entry.uploadId ? jobErrors[entry.uploadId] : undefined)
            const busy = entry.status === 'queued' || entry.status === 'uploading'
            return (
              <li key={entry.key} className={styles.file}>
                <Icon size={20} aria-hidden="true" className={styles.fileIcon} />
                <div className={styles.fileMain}>
                  <p className={styles.fileName}>{entry.file.name}</p>
                  <p className={styles.fileMeta}>
                    <span className={styles[`st_${entry.status}`]}>{STATUS_TEXT[entry.status]}</span> · {mediaSummary(entry)}
                  </p>
                  {entry.status === 'uploading' ? (
                    <ProgressBar value={entry.progress} label={`Wysyłanie: ${entry.file.name}`} />
                  ) : null}
                  {error ? <p className={styles.fileError}>{error}</p> : null}
                </div>
                {busy ? (
                  <Button size="sm" variant="ghost" onClick={() => onCancel(entry.key)}>
                    Anuluj
                  </Button>
                ) : (
                  <button
                    type="button"
                    className={styles.remove}
                    aria-label={`Usuń z listy: ${entry.file.name}`}
                    onClick={() => onRemove(entry.key)}
                  >
                    <X size={16} aria-hidden="true" />
                  </button>
                )}
              </li>
            )
          })}
        </ul>
      ) : null}
    </div>
  )
}
