import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { apiFetch } from '../../api/client'
import type { Reporter } from '../../api/types'
import { Button } from '../../components/Button'
import { Dialog, DialogClose } from '../../components/Dialog'
import { TextField } from '../../components/Field'
import { useToast } from '../../components/toast-context'
import { formatDateTime } from '../../format'
import { messageOf } from '../auth/errors'
import './admin.css'

const REPORTERS_KEY = ['reporters'] as const
const MIN_PHOTOS = 3
const MAX_PHOTOS = 10
const MAX_PHOTO_BYTES = 5 * 1024 * 1024
const TYPES = ['image/jpeg', 'image/png']

interface Photo {
  key: number
  file: File
  /** Adres miniatury (`blob:`): zwalniany po usunięciu zdjęcia, wysłaniu i opuszczeniu strony. */
  url: string
}

/** Zawartość pliku jako base64 (format API z M4); plik zostaje tylko w pamięci. */
function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '')
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

function photoErrors(photos: Photo[]): Map<number, string> {
  const errors = new Map<number, string>()
  photos.forEach((photo, i) => {
    if (!TYPES.includes(photo.file.type)) errors.set(i, `Zdjęcie ${i + 1}: dozwolone są tylko pliki JPEG i PNG.`)
    else if (photo.file.size > MAX_PHOTO_BYTES) errors.set(i, `Zdjęcie ${i + 1} jest większe niż 5 MB.`)
  })
  return errors
}

function countError(count: number): string | null {
  if (count < MIN_PHOTOS) return `Dodaj co najmniej ${MIN_PHOTOS} zdjęcia (wybrano ${count}).`
  if (count > MAX_PHOTOS) return `Możesz dodać najwyżej ${MAX_PHOTOS} zdjęć (wybrano ${count}).`
  return null
}

/** Profile reporterów (WF-42): reporter w materiale nie jest maskowany. */
export function ReportersPage() {
  const client = useQueryClient()
  const toast = useToast()
  const reporters = useQuery({ queryKey: REPORTERS_KEY, queryFn: () => apiFetch<Reporter[]>('/api/reporters') })
  const [toDelete, setToDelete] = useState<Reporter | null>(null)

  const remove = useMutation({
    mutationFn: (profile: Reporter) => apiFetch<void>(`/api/reporters/${profile.id}`, { method: 'DELETE' }),
    onSuccess: (_result, profile) => {
      setToDelete(null)
      toast({ title: `Usunięto profil ${profile.name}`, tone: 'success' })
      void client.invalidateQueries({ queryKey: REPORTERS_KEY })
    },
    onError: (error) => {
      setToDelete(null)
      toast({ title: 'Nie usunięto profilu', description: messageOf(error), tone: 'error' })
    },
  })

  return (
    <>
      <div className="page-header">
        <h1>Reporterzy</h1>
      </div>
      <p className="page-intro">
        Twarz i głos reportera z profilu nie są maskowane, gdy operator wybierze go w zadaniu.
      </p>
      <NewProfile />
      {reporters.isPending && <p role="status">Wczytywanie profili…</p>}
      {reporters.isError && (
        <div className="alert" role="alert">
          <p>{messageOf(reporters.error)}</p>
        </div>
      )}
      {reporters.data && reporters.data.length === 0 && (
        <div className="empty">
          <p>Nie ma jeszcze profili reporterów.</p>
        </div>
      )}
      {reporters.data && reporters.data.length > 0 && (
        <table className="table">
          <caption className="visually-hidden">Profile reporterów</caption>
          <thead>
            <tr>
              <th scope="col">Imię i nazwisko</th>
              <th scope="col" className="num">
                Zdjęcia
              </th>
              <th scope="col">Próbka głosu</th>
              <th scope="col">Utworzono</th>
              <th scope="col">Działania</th>
            </tr>
          </thead>
          <tbody>
            {reporters.data.map((profile) => (
              <tr key={profile.id}>
                <th scope="row">{profile.name}</th>
                <td className="num">{profile.photo_count}</td>
                <td>{profile.has_voice ? 'Tak' : 'Nie'}</td>
                <td>{formatDateTime(profile.created_at)}</td>
                <td>
                  <Button variant="quiet" aria-label={`Usuń profil ${profile.name}`} onClick={() => setToDelete(profile)}>
                    Usuń
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <Dialog
        open={toDelete !== null}
        onOpenChange={(open) => {
          if (!open) setToDelete(null)
        }}
        tone="danger"
        title={toDelete ? `Usunąć profil ${toDelete.name}?` : ''}
        description="Wzorce twarzy i głosu zostaną trwale usunięte. Zadania już utworzone nie zmienią się."
        footer={
          <>
            <DialogClose asChild>
              <Button>Anuluj</Button>
            </DialogClose>
            <Button variant="danger" busy={remove.isPending} onClick={() => toDelete && remove.mutate(toDelete)}>
              Usuń profil
            </Button>
          </>
        }
      />
    </>
  )
}

function NewProfile() {
  const client = useQueryClient()
  const toast = useToast()
  const [name, setName] = useState('')
  const [nameError, setNameError] = useState<string | null>(null)
  const [photos, setPhotos] = useState<Photo[]>([])
  const [errors, setErrors] = useState<Map<number, string>>(new Map())
  const [formError, setFormError] = useState<string | null>(null)
  const nextKey = useRef(0)
  const inputId = useId()
  const hintId = useId()
  const latest = useRef<Photo[]>([])

  useEffect(() => {
    latest.current = photos
  }, [photos])
  // Miniatury zwalniane także po opuszczeniu strony.
  useEffect(() => () => latest.current.forEach((p) => URL.revokeObjectURL(p.url)), [])

  const resetErrors = () => {
    setErrors(new Map())
    setFormError(null)
  }

  const add = (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (!files.length) return
    resetErrors()
    setPhotos((current) => [...current, ...files.map((file) => ({ key: nextKey.current++, file, url: URL.createObjectURL(file) }))])
  }

  const removePhoto = (photo: Photo) => {
    URL.revokeObjectURL(photo.url)
    resetErrors()
    setPhotos((current) => current.filter((p) => p.key !== photo.key))
  }

  const create = useMutation({
    mutationFn: async () => {
      const encoded = await Promise.all(photos.map((p) => toBase64(p.file)))
      return apiFetch<Reporter>('/api/reporters', { method: 'POST', json: { name: name.trim(), photos: encoded } })
    },
    onSuccess: () => {
      photos.forEach((p) => URL.revokeObjectURL(p.url))
      setPhotos([])
      toast({ title: `Profil ${name.trim()} zapisany`, tone: 'success' })
      setName('')
      void client.invalidateQueries({ queryKey: REPORTERS_KEY })
    },
    onError: (error) => {
      const message = messageOf(error)
      // Błąd dotyczący jednego zdjęcia („Zdjęcie 2: …”) trafia przy jego miniaturze.
      const match = /^Zdjęcie (\d+)/.exec(message)
      const index = match ? Number(match[1]) - 1 : -1
      if (index >= 0 && index < photos.length) setErrors(new Map([[index, message]]))
      else setFormError(message)
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    resetErrors()
    const missingName = name.trim() ? null : 'Wpisz imię i nazwisko reportera.'
    setNameError(missingName)
    const perPhoto = photoErrors(photos)
    const count = countError(photos.length)
    setErrors(perPhoto)
    setFormError(count)
    if (missingName || count || perPhoto.size) return
    create.mutate()
  }

  return (
    <section className="panel admin-form" aria-labelledby="nowy-profil">
      <h2 id="nowy-profil">Nowy profil</h2>
      <form onSubmit={submit} noValidate>
        <TextField label="Imię i nazwisko" value={name} onChange={(e) => setName(e.target.value)} error={nameError} autoComplete="off" />
        <div className="field">
          <label htmlFor={inputId} className="field-label">
            Zdjęcia twarzy
          </label>
          <p id={hintId} className="field-hint">
            Od 3 do 10 zdjęć JPEG lub PNG, każde do 5 MB. Na każdym widać jedną twarz: reportera. Zdjęcia nie są
            zapisywane na serwerze, tylko wzorzec twarzy.
          </p>
          <input id={inputId} type="file" multiple accept={TYPES.join(',')} aria-describedby={hintId} onChange={add} className="file-input" />
        </div>
        {photos.length > 0 && (
          <ul className="thumbnails" aria-label="Wybrane zdjęcia">
            {photos.map((photo, i) => (
              <li key={photo.key} className={errors.has(i) ? 'thumbnail has-error' : 'thumbnail'}>
                <img src={photo.url} alt={`Zdjęcie ${i + 1}: ${photo.file.name}`} />
                <Button variant="quiet" aria-label={`Usuń zdjęcie ${i + 1}`} onClick={() => removePhoto(photo)}>
                  Usuń
                </Button>
                {errors.has(i) && <p className="field-error">{errors.get(i)}</p>}
              </li>
            ))}
          </ul>
        )}
        {(formError || errors.size > 0) && (
          <div className="alert" role="alert">
            <p>{formError ?? 'Popraw zaznaczone zdjęcia.'}</p>
          </div>
        )}
        <Button variant="primary" type="submit" busy={create.isPending}>
          Dodaj profil
        </Button>
      </form>
    </section>
  )
}
