import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ImagePlus, Mic, X } from 'lucide-react'
import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { reporters } from '../../api/endpoints'
import { formatBytes } from '../../format'
import { Button } from '../../ui/Button'
import { Dialog } from '../../ui/Dialog'
import { TextField } from '../../ui/fields'
import { Alert } from '../../ui/parts'
import { useToast } from '../../ui/Toast'
import { MAX_PHOTOS, MIN_PHOTOS, PHOTO_TYPES, VOICE_ACCEPT, VOICE_HINT, photoProblem, toBase64, voiceProblem } from './photos'
import styles from './ReportersPage.module.css'

interface Photo {
  key: string
  file: File
  url: string | null
}

let counter = 0

/**
 * Nowy profil reportera: nazwa i 3–10 zdjęć twarzy. Zdjęcia są tylko w pamięci karty
 * (bez ``localStorage``) i trafiają do backendu raz, w treści żądania.
 */
export function ReporterForm({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const client = useQueryClient()
  const notify = useToast()
  const inputId = useId()
  const fileRef = useRef<HTMLInputElement>(null)
  const [name, setName] = useState('')
  const [photos, setPhotos] = useState<Photo[]>([])
  const [problems, setProblems] = useState<string[]>([])
  const [voice, setVoice] = useState<File | null>(null)
  const [voiceError, setVoiceError] = useState<string | null>(null)
  const voiceId = useId()
  const [nameError, setNameError] = useState<string | null>(null)

  const photosRef = useRef(photos)
  useEffect(() => {
    photosRef.current = photos
  }, [photos])
  useEffect(() => () => photosRef.current.forEach(revoke), [])

  const reset = () => {
    photos.forEach(revoke)
    setPhotos([])
    setName('')
    setProblems([])
    setNameError(null)
    setVoice(null)
    setVoiceError(null)
    create.reset()
  }

  const create = useMutation({
    mutationFn: async () =>
      reporters.create(
        name.trim(),
        await Promise.all(photos.map((p) => toBase64(p.file))),
        voice ? await toBase64(voice) : undefined,
      ),
    onSuccess: (reporter) => {
      void client.invalidateQueries({ queryKey: ['reporters'] })
      notify(`Dodano profil: ${reporter.name}.`, 'success')
      reset()
      onOpenChange(false)
    },
  })

  const add = (files: FileList | null) => {
    if (!files) return
    const found: string[] = []
    const next = [...photos]
    for (const file of Array.from(files)) {
      const problem = photoProblem(file)
      if (problem) found.push(problem)
      else if (next.length >= MAX_PHOTOS) found.push(`${file.name}: profil może mieć najwyżej ${MAX_PHOTOS} zdjęć.`)
      else next.push({ key: `p${++counter}`, file, url: preview(file) })
    }
    setPhotos(next)
    setProblems(found)
    if (fileRef.current) fileRef.current.value = ''
  }

  const remove = (key: string) => {
    const photo = photos.find((p) => p.key === key)
    if (photo) revoke(photo)
    setPhotos(photos.filter((p) => p.key !== key))
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const missingName = name.trim() ? null : 'Podaj nazwę profilu.'
    setNameError(missingName)
    const tooFew =
      photos.length < MIN_PHOTOS ? [`Dodaj co najmniej ${MIN_PHOTOS} zdjęcia twarzy (teraz: ${photos.length}).`] : []
    setProblems(tooFew)
    if (missingName || tooFew.length) return
    create.mutate()
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) reset()
        onOpenChange(next)
      }}
      title="Nowy profil reportera"
      description="Twarz i głos reportera nie będą maskowane w materiałach, do których go przypiszesz."
    >
      <form className={styles.form} onSubmit={submit} noValidate>
        <TextField
          label="Nazwa profilu"
          hint="Np. imię i nazwisko reportera. Widoczna dla operatorów przy tworzeniu zadania."
          value={name}
          maxLength={128}
          error={nameError}
          onChange={(e) => setName(e.target.value)}
          autoComplete="off"
        />
        <div className={styles.photosField}>
          <p className={styles.label}>Zdjęcia twarzy</p>
          <p className={styles.hint} id={`${inputId}-hint`}>
            Od {MIN_PHOTOS} do {MAX_PHOTOS} zdjęć JPEG lub PNG, każde do 5 MB. Najlepiej różne ujęcia, z dobrze
            widoczną twarzą.
          </p>
          <div className={styles.pick}>
            <label htmlFor={inputId} className={styles.browse} data-disabled={photos.length >= MAX_PHOTOS || undefined}>
              <ImagePlus aria-hidden="true" size={16} /> Wybierz zdjęcia twarzy
            </label>
            <input
              ref={fileRef}
              id={inputId}
              type="file"
              multiple
              accept={PHOTO_TYPES.join(',')}
              className="visually-hidden"
              aria-describedby={`${inputId}-hint`}
              disabled={photos.length >= MAX_PHOTOS}
              onChange={(e) => add(e.target.files)}
            />
          </div>
        </div>
        {photos.length > 0 && (
          <ul className={styles.thumbs} aria-label={`Wybrane zdjęcia: ${photos.length} z ${MAX_PHOTOS}`}>
            {photos.map((p, i) => (
              <li key={p.key} className={styles.thumb}>
                {p.url ? <img src={p.url} alt={`Zdjęcie ${i + 1}`} /> : <span className={styles.noPreview} />}
                <span className={styles.thumbName} title={p.file.name}>
                  {p.file.name}
                  <br />
                  {formatBytes(p.file.size)}
                </span>
                <button
                  type="button"
                  className={styles.thumbRemove}
                  aria-label={`Usuń zdjęcie ${i + 1}: ${p.file.name}`}
                  onClick={() => remove(p.key)}
                >
                  <X aria-hidden="true" size={14} />
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className={styles.photosField}>
          <p className={styles.label}>Próbka głosu (opcjonalnie)</p>
          <p className={styles.hint} id={`${voiceId}-hint`}>
            {VOICE_HINT} Bez próbki reporter jest rozpoznawany tylko po twarzy.
          </p>
          <div className={styles.pick}>
            <label htmlFor={voiceId} className={styles.browse}>
              <Mic aria-hidden="true" size={16} /> {voice ? 'Zmień próbkę głosu' : 'Wybierz próbkę głosu'}
            </label>
            <input
              id={voiceId}
              type="file"
              accept={VOICE_ACCEPT}
              className="visually-hidden"
              aria-describedby={`${voiceId}-hint`}
              onChange={(e) => {
                const file = e.target.files?.[0] ?? null
                e.target.value = ''
                if (!file) return
                const problem = voiceProblem(file)
                setVoiceError(problem)
                setVoice(problem ? null : file)
              }}
            />
          </div>
          {voice ? (
            <p className={styles.voiceChosen}>
              {voice.name} ({formatBytes(voice.size)}){' '}
              <Button size="sm" variant="ghost" onClick={() => setVoice(null)}>
                Usuń próbkę
              </Button>
            </p>
          ) : null}
          {voiceError ? (
            <p className={styles.problems} role="alert">
              {voiceError}
            </p>
          ) : null}
        </div>
        {problems.length > 0 && (
          <ul className={styles.problems} role="alert">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
        {create.isError && (
          <Alert tone="danger" title="Nie udało się utworzyć profilu">
            {create.error.message}
          </Alert>
        )}
        <div className={styles.formActions}>
          <Button
            variant="secondary"
            onClick={() => {
              reset()
              onOpenChange(false)
            }}
          >
            Anuluj
          </Button>
          <Button type="submit" variant="primary" loading={create.isPending}>
            {create.isPending && voice ? 'Przetwarzanie próbki…' : 'Utwórz profil'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

function preview(file: File): string | null {
  return typeof URL.createObjectURL === 'function' ? URL.createObjectURL(file) : null
}

function revoke(photo: Photo) {
  if (photo.url) URL.revokeObjectURL(photo.url)
}
