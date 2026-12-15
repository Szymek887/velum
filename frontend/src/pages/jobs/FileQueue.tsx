import { useId, useState, type DragEvent } from 'react'
import { Button } from '../../components/Button'
import { ProgressBar } from '../../components/ProgressBar'
import { formatSize } from '../../format'
import type { FileUpload, StoredUpload } from '../../upload/uploader'
import { MAX_FILES, mediaSummary, STATE_LABEL } from './labels'

interface FileQueueProps {
  uploads: FileUpload[]
  /** Przyczyny odrzucenia przy tworzeniu zadań, według identyfikatora wysyłki. */
  jobErrors: Record<string, string>
  leftovers: StoredUpload[]
  /** Ostatnia zmiana stanu pliku do ogłoszenia przez czytnik ekranu (WCAG 4.1.3). */
  announcement: string
  onFiles: (files: File[]) => void
  onRemove: (upload: FileUpload) => void
  onDiscardLeftover: (entry: StoredUpload) => void
}

/** Pliki partii: wybór przyciskiem albo przeciągnięciem, postęp i działania na pliku. */
export function FileQueue({ uploads, jobErrors, leftovers, announcement, onFiles, onRemove, onDiscardLeftover }: FileQueueProps) {
  const inputId = useId()
  const hintId = `${inputId}-podpowiedz`
  const [dragging, setDragging] = useState(false)
  const onDrop = (event: DragEvent) => {
    event.preventDefault()
    setDragging(false)
    onFiles(Array.from(event.dataTransfer.files))
  }

  return (
    <div className="file-queue">
      {leftovers.length > 0 && (
        <div className="notice">
          <p>Niedokończone wysyłki z tej karty. Wskaż te same pliki, żeby dokończyć wysyłkę.</p>
          <ul className="leftovers">
            {leftovers.map((entry) => (
              <li key={entry.id}>
                <span>
                  {entry.name} ({formatSize(entry.size)})
                </span>
                <Button variant="quiet" onClick={() => onDiscardLeftover(entry)} aria-label={`Porzuć wysyłkę ${entry.name}`}>
                  Porzuć
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div
        className={dragging ? 'dropzone dropzone-active' : 'dropzone'}
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <p className="dropzone-text">Przeciągnij pliki tutaj albo</p>
        <input
          id={inputId}
          type="file"
          multiple
          className="visually-hidden file-input"
          accept=".mp4,.mov,.mp3,video/mp4,video/quicktime,audio/mpeg"
          aria-describedby={hintId}
          onChange={(event) => {
            onFiles(Array.from(event.target.files ?? []))
            event.target.value = ''
          }}
        />
        <label htmlFor={inputId} className="btn btn-secondary file-button">
          Wybierz pliki z dysku
        </label>
        <p className="field-hint" id={hintId}>
          Od 1 do {MAX_FILES} plików w partii, każdy do 30 minut, od 720p do 4K. MP4 i MOV (H.264, H.265, AAC) albo MP3.
        </p>
      </div>
      {uploads.length > 0 && (
        <ul className="files">
          {uploads.map((upload) => (
            <FileRow
              key={upload.snapshot.key}
              upload={upload}
              jobError={upload.snapshot.uploadId ? jobErrors[upload.snapshot.uploadId] : undefined}
              onRemove={onRemove}
            />
          ))}
        </ul>
      )}
      <p className="visually-hidden" aria-live="polite">
        {announcement}
      </p>
    </div>
  )
}

function FileRow({ upload, jobError, onRemove }: { upload: FileUpload; jobError?: string; onRemove: (u: FileUpload) => void }) {
  const { snapshot } = upload
  const { state } = snapshot
  const showProgress = state === 'uploading' || state === 'paused' || state === 'failed' || state === 'waiting'
  const error = jobError ?? snapshot.error
  return (
    <li className={`file file-${state}`} aria-label={snapshot.name}>
      <div className="file-head">
        <span className="file-name">{snapshot.name}</span>
        <span className="file-size">{formatSize(snapshot.size)}</span>
        <span className="file-state">{STATE_LABEL[state]}</span>
      </div>
      {showProgress && (
        <ProgressBar
          label={`Wysyłanie ${snapshot.name}`}
          value={snapshot.size ? snapshot.sent / snapshot.size : 0}
          valueText={`${formatSize(snapshot.sent)} z ${formatSize(snapshot.size)}`}
        />
      )}
      {state === 'verifying' && <ProgressBar label={`Sprawdzanie ${snapshot.name}`} value={null} valueText="sprawdzanie" />}
      {state === 'ready' && snapshot.media && <p className="file-media">{mediaSummary(snapshot.media)}</p>}
      {error && <p className="file-error">{error}</p>}
      <div className="file-actions">
        {state === 'uploading' && (
          <Button variant="quiet" onClick={() => upload.pause()} aria-label={`Wstrzymaj ${snapshot.name}`}>
            Wstrzymaj
          </Button>
        )}
        {(state === 'paused' || state === 'failed') && (
          <Button variant="quiet" onClick={() => void upload.resume()} aria-label={`Wznów ${snapshot.name}`}>
            Wznów
          </Button>
        )}
        <Button variant="quiet" onClick={() => onRemove(upload)} aria-label={`Usuń ${snapshot.name}`}>
          Usuń
        </Button>
      </div>
    </li>
  )
}
