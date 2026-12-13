import { useMutation, useQuery } from '@tanstack/react-query'
import type { FormEvent } from 'react'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import { ApiError } from '../../../api/client'
import { jobs, reporters, settings } from '../../../api/endpoints'
import type { AudioRedaction, Category, JobCreate, Language, MaskStyle } from '../../../api/types'
import { formatPeriod } from '../../../format'
import { AUDIO_REDACTION, CATEGORY, LANGUAGE, MASK_STYLE } from '../../../teksty'
import { Button } from '../../../ui/Button'
import { CheckboxField, RadioGroup, SelectField, TextField } from '../../../ui/fields'
import { Alert, PageHeader, Panel } from '../../../ui/parts'
import { useToast } from '../../../ui/Toast'
import { FilePicker } from './FilePicker'
import styles from './NewJobPage.module.css'
import { isAudio, useUploadQueue } from './useUploadQueue'

const UNITS = [
  { value: 86400, label: 'dni' },
  { value: 3600, label: 'godziny' },
  { value: 60, label: 'minuty' },
  { value: 1, label: 'sekundy' },
] as const

/** Największa jednostka, która dzieli okres bez reszty: 7 dni zamiast 604800 s. */
export function splitPeriod(seconds: number): { amount: number; unit: number } {
  const unit = UNITS.find((u) => seconds % u.value === 0)?.value ?? 1
  return { amount: seconds / unit, unit }
}

const ALL_CATEGORIES: Category[] = ['twarze', 'tekst', 'glos']

export default function NewJobPage() {
  const navigate = useNavigate()
  const notify = useToast()
  const queue = useUploadQueue()
  const [notice, setNotice] = useState<string | null>(null)
  const [categories, setCategories] = useState<Category[]>(ALL_CATEGORIES)
  const [strict, setStrict] = useState(false)
  const [language, setLanguage] = useState<Language>('auto')
  const [reporterIds, setReporterIds] = useState<number[]>([])
  const [maskStyle, setMaskStyle] = useState<MaskStyle>('wypelnienie')
  const [redaction, setRedaction] = useState<AudioRedaction>('bip')
  const [retention, setRetention] = useState<{ amount: string; unit: number } | null>(null)
  const [jobErrors, setJobErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)

  const reporterList = useQuery({ queryKey: ['reporters'], queryFn: reporters.list })
  const retentionInfo = useQuery({ queryKey: ['settings', 'retention'], queryFn: settings.retention })

  const live = queue.entries.filter((e) => e.status !== 'cancelled' && e.status !== 'rejected')
  const ready = live.filter((e) => e.status === 'ready')
  const busy = live.some((e) => e.status === 'queued' || e.status === 'uploading')
  const hasAudio = live.some(isAudio)
  const hasVideo = live.some((e) => !isAudio(e))
  const onlyAudio = hasAudio && !hasVideo

  // WF-08: dla MP3 dostępny jest tylko Głos; partia z MP3 ma więc wspólną kategorię Głos.
  const effectiveCategories = hasAudio ? (['glos'] as Category[]) : categories

  const retentionValue = useMemo(() => {
    if (retention) return retention
    if (!retentionInfo.data) return null
    const { amount, unit } = splitPeriod(retentionInfo.data.default_retention_s)
    return { amount: String(amount), unit }
  }, [retention, retentionInfo.data])

  const retentionSeconds = retentionValue ? Number(retentionValue.amount) * retentionValue.unit : null
  const retentionError = (() => {
    if (!retentionInfo.data || retentionSeconds === null) return null
    const { min_retention_s: min, max_retention_s: max } = retentionInfo.data
    if (!Number.isInteger(retentionSeconds) || retentionSeconds < min || retentionSeconds > max) {
      return `Podaj okres od ${formatPeriod(min)} do ${formatPeriod(max)}`
    }
    return null
  })()

  const create = useMutation({
    mutationFn: (body: JobCreate) => jobs.create(body),
  })

  const toggleCategory = (category: Category, checked: boolean) => {
    setCategories((current) => (checked ? [...current, category] : current.filter((c) => c !== category)))
  }

  const toggleReporter = (id: number, checked: boolean) => {
    setReporterIds((current) => (checked ? [...current, id] : current.filter((r) => r !== id)))
  }

  const reporterWithoutVoice = hasAudio
    ? (reporterList.data ?? []).filter((r) => reporterIds.includes(r.id) && !r.has_voice)
    : []

  const canSubmit =
    ready.length > 0 && !busy && effectiveCategories.length > 0 && !retentionError && reporterWithoutVoice.length === 0

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!canSubmit) return
    setFormError(null)
    setJobErrors({})
    try {
      const result = await create.mutateAsync({
        upload_ids: ready.map((e) => e.uploadId as string),
        categories: effectiveCategories,
        text_strict_mode: effectiveCategories.includes('tekst') && strict,
        language,
        reporter_ids: reporterIds,
        retention_s: retentionSeconds,
        mask_style: maskStyle,
        audio_redaction: redaction,
      })
      const created = result.results.filter((r) => r.job_id)
      const failed = result.results.filter((r) => r.error)
      if (failed.length) {
        setJobErrors(Object.fromEntries(failed.map((r) => [r.upload_id, r.error as string])))
        for (const entry of ready) {
          if (created.some((r) => r.upload_id === entry.uploadId)) queue.remove(entry.key)
        }
        setFormError(
          created.length
            ? `Utworzono zadania: ${created.length}. Nie udało się dla plików: ${failed.length} (przyczyny przy plikach).`
            : 'Nie utworzono żadnego zadania (przyczyny przy plikach).',
        )
        return
      }
      notify(created.length === 1 ? 'Utworzono zadanie. Analiza rozpocznie się wkrótce.' : `Utworzono zadania: ${created.length}.`, 'success')
      navigate('/zadania')
    } catch (error) {
      setFormError(error instanceof ApiError ? error.message : 'Nie udało się utworzyć zadań')
    }
  }

  return (
    <>
      <PageHeader title="Nowe zadanie" description="Wgraj materiał i wybierz, co ma zostać zanonimizowane." />
      <form onSubmit={submit} className={styles.layout} noValidate>
        <Panel title="1. Materiał" className={styles.filesPanel}>
          <FilePicker
            entries={queue.entries}
            onAdd={(files) => setNotice(queue.add(files))}
            onCancel={queue.cancel}
            onRemove={queue.remove}
            jobErrors={jobErrors}
          />
          {notice ? <Alert tone="warning" title={notice} /> : null}
        </Panel>

        <Panel title="2. Ustawienia" className={styles.config}>
          <fieldset className={styles.fieldset}>
            <legend className={styles.legend}>Co anonimizować</legend>
            {ALL_CATEGORIES.map((category) => (
              <CheckboxField
                key={category}
                label={CATEGORY[category]}
                checked={effectiveCategories.includes(category)}
                disabled={hasAudio}
                onChange={(e) => toggleCategory(category, e.target.checked)}
              />
            ))}
            {hasAudio ? (
              <p className={styles.note}>
                {onlyAudio
                  ? 'Dla plików MP3 dostępna jest tylko kategoria Głos.'
                  : 'Partia zawiera plik MP3, więc wszystkie pliki dostaną tylko kategorię Głos. Aby maskować obraz, wyślij wideo osobno.'}
              </p>
            ) : null}
            {effectiveCategories.length === 0 ? <p className={styles.error}>Wybierz co najmniej jedną kategorię.</p> : null}
          </fieldset>

          {effectiveCategories.includes('tekst') ? (
            <CheckboxField
              label="Tryb ścisły dla tekstu"
              hint="Maskuje każdy odczytany tekst, nie tylko rozpoznane dane osobowe."
              checked={strict}
              onChange={(e) => setStrict(e.target.checked)}
            />
          ) : null}

          <SelectField label="Język nagrania" value={language} onChange={(e) => setLanguage(e.target.value as Language)}>
            {(Object.keys(LANGUAGE) as Language[]).map((l) => (
              <option key={l} value={l}>
                {LANGUAGE[l]}
              </option>
            ))}
          </SelectField>

          <fieldset className={styles.fieldset}>
            <legend className={styles.legend}>Reporterzy w materiale</legend>
            <p className={styles.note}>Twarz i głos wybranych osób nie będą anonimizowane.</p>
            {reporterList.data?.length ? (
              reporterList.data.map((r) => (
                <CheckboxField
                  key={r.id}
                  label={r.name}
                  hint={r.has_voice ? 'Zdjęcia i próbka głosu' : 'Tylko zdjęcia (bez próbki głosu)'}
                  checked={reporterIds.includes(r.id)}
                  disabled={hasAudio && !r.has_voice && !reporterIds.includes(r.id)}
                  onChange={(e) => toggleReporter(r.id, e.target.checked)}
                />
              ))
            ) : (
              <p className={styles.note}>{reporterList.isPending ? 'Wczytywanie profili…' : 'Brak profili reporterów.'}</p>
            )}
            {reporterWithoutVoice.length ? (
              <p className={styles.error}>
                Do pliku MP3 można wybrać tylko profil z próbką głosu. Odznacz: {reporterWithoutVoice.map((r) => r.name).join(', ')}.
              </p>
            ) : null}
            {reporterIds.length > 0 && hasVideo ? (
              <Alert tone="info">
                Gdy reporter jest w kadrze razem z drugą osobą, system może nie rozpoznać, kto mówi, i zmienić głos
                reportera. Sprawdź to w przeglądzie.
              </Alert>
            ) : null}
          </fieldset>

          {hasVideo ? (
            <RadioGroup
              legend="Styl maski"
              name="mask_style"
              inline
              value={maskStyle}
              onChange={setMaskStyle}
              options={(Object.keys(MASK_STYLE) as MaskStyle[]).map((v) => ({ value: v, label: MASK_STYLE[v] }))}
            />
          ) : null}

          <RadioGroup
            legend="Wycięte słowa w dźwięku"
            name="audio_redaction"
            inline
            value={redaction}
            onChange={setRedaction}
            options={(Object.keys(AUDIO_REDACTION) as AudioRedaction[]).map((v) => ({ value: v, label: AUDIO_REDACTION[v] }))}
          />

          {retentionValue ? (
            <fieldset className={styles.fieldset}>
              <legend className={styles.legend}>Przechowywanie oryginału</legend>
              <div className={styles.retention}>
                <TextField
                  label="Okres"
                  type="number"
                  min={1}
                  inputMode="numeric"
                  value={retentionValue.amount}
                  onChange={(e) => setRetention({ amount: e.target.value, unit: retentionValue.unit })}
                  error={retentionError}
                />
                <SelectField
                  label="Jednostka"
                  value={retentionValue.unit}
                  onChange={(e) => setRetention({ amount: retentionValue.amount, unit: Number(e.target.value) })}
                >
                  {UNITS.map((u) => (
                    <option key={u.value} value={u.value}>
                      {u.label}
                    </option>
                  ))}
                </SelectField>
              </div>
              <p className={styles.note}>Po tym czasie od zatwierdzenia lub odrzucenia oryginał zostanie trwale usunięty.</p>
            </fieldset>
          ) : null}
        </Panel>

        <div className={styles.footer}>
          {formError ? <Alert tone="danger" title={formError} /> : null}
          <div className={styles.footerRow}>
            <p className={styles.note} aria-live="polite">
              {busy
                ? 'Trwa wysyłanie plików…'
                : ready.length
                  ? `Gotowe do utworzenia zadań: ${ready.length}`
                  : 'Dodaj co najmniej jeden plik.'}
            </p>
            <Button type="submit" variant="primary" loading={create.isPending} disabled={!canSubmit}>
              {ready.length > 1 ? `Utwórz zadania (${ready.length})` : 'Utwórz zadanie'}
            </Button>
          </div>
        </div>
      </form>
    </>
  )
}
