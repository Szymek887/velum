import type { Category, Reporter, Retention } from '../../api/types'
import { Checkbox } from '../../components/Checkbox'
import { Field } from '../../components/Field'
import { RadioGroup } from '../../components/RadioGroup'
import { Select } from '../../components/Select'
import { CATEGORY_ORDER, retentionRange, type JobConfig, type RetentionUnit } from './jobConfig'

type Change = (patch: Partial<JobConfig>) => void

const CATEGORY: Record<Category, { label: string; description: string }> = {
  twarze: { label: 'Twarze', description: 'Wszystkie osoby poza reporterem.' },
  tekst: {
    label: 'Tekst w kadrze i tablice rejestracyjne',
    description: 'Dane osobowe w napisach i dokumentach; tablice zawsze.',
  },
  glos: {
    label: 'Głos i dane osobowe w mowie',
    description: 'Wycięcie danych osobowych z wypowiedzi i zmiana głosu osób postronnych.',
  },
}

interface CategoriesProps {
  config: JobConfig
  hasMp3: boolean
  error?: string | null
  onChange: Change
}

export function CategoriesSection({ config, hasMp3, error, onChange }: CategoriesProps) {
  const selected = new Set(config.categories)
  if (hasMp3) selected.add('glos')
  const toggle = (category: Category, on: boolean) => {
    const next = new Set(config.categories)
    if (on) next.add(category)
    else next.delete(category)
    onChange({ categories: CATEGORY_ORDER.filter((c) => next.has(c)) })
  }
  return (
    <section className="panel" aria-labelledby="sekcja-kategorie">
      <h2 id="sekcja-kategorie">Co pseudonimizujemy?</h2>
      <fieldset className="fieldset">
        <legend className="visually-hidden">Kategorie danych</legend>
        <div className="choices">
          {CATEGORY_ORDER.map((category) => (
            <Checkbox
              key={category}
              label={CATEGORY[category].label}
              description={CATEGORY[category].description}
              checked={selected.has(category)}
              disabled={hasMp3 && category === 'glos'}
              onCheckedChange={(on) => toggle(category, on)}
            />
          ))}
        </div>
        {hasMp3 && <p className="field-hint">Dla MP3 dostępna tylko kategoria Głos.</p>}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
      </fieldset>
      <RadioGroup
        legend="Język mowy"
        inline
        value={config.language}
        onValueChange={(language) => onChange({ language })}
        options={[
          { value: 'pl', label: 'Polski' },
          { value: 'en', label: 'Angielski' },
          { value: 'auto', label: 'Automatycznie' },
        ]}
      />
      <div className="options">
        <Checkbox
          label="Tryb ścisły dla tekstu"
          description="Maskuje cały wykryty tekst, nie tylko dane osobowe."
          checked={selected.has('tekst') && config.textStrict}
          disabled={!selected.has('tekst')}
          onCheckedChange={(textStrict) => onChange({ textStrict })}
        />
        <RadioGroup
          legend="Wygląd maski"
          inline
          value={config.maskStyle}
          onValueChange={(maskStyle) => onChange({ maskStyle })}
          options={[
            { value: 'wypelnienie', label: 'Jednolite wypełnienie' },
            { value: 'pikselizacja', label: 'Pikselizacja' },
          ]}
        />
        <RadioGroup
          legend="W miejscu usuniętych słów"
          inline
          value={config.audioRedaction}
          onValueChange={(audioRedaction) => onChange({ audioRedaction })}
          options={[
            { value: 'bip', label: 'Sygnał (bip)' },
            { value: 'cisza', label: 'Cisza' },
          ]}
        />
      </div>
    </section>
  )
}

interface ReportersProps {
  config: JobConfig
  reporters: Reporter[] | undefined
  hasMp3: boolean
  onChange: Change
}

export function ReportersSection({ config, reporters, hasMp3, onChange }: ReportersProps) {
  const toggle = (id: number, on: boolean) =>
    onChange({ reporterIds: on ? [...config.reporterIds, id] : config.reporterIds.filter((r) => r !== id) })
  return (
    <section className="panel" aria-labelledby="sekcja-reporter">
      <h2 id="sekcja-reporter">Reporter w materiale</h2>
      {reporters === undefined && <p role="status">Wczytywanie profili…</p>}
      {reporters?.length === 0 && <p className="muted">Brak profili reporterów. Profile zakłada administrator.</p>}
      {reporters && reporters.length > 0 && (
        <fieldset className="fieldset">
          <legend className="visually-hidden">Reporterzy, których twarz i głos zostają</legend>
          <div className="choices reporters">
            {reporters.map((reporter) => {
              const blocked = hasMp3 && !reporter.has_voice
              return (
                <Checkbox
                  key={reporter.id}
                  label={reporter.name}
                  description={
                    reporter.has_voice ? 'Zdjęcia i próbka głosu' : blocked ? 'Bez próbki głosu: niedostępny dla partii z MP3' : 'Same zdjęcia, bez próbki głosu'
                  }
                  checked={!blocked && config.reporterIds.includes(reporter.id)}
                  disabled={blocked}
                  onCheckedChange={(on) => toggle(reporter.id, on)}
                />
              )
            })}
          </div>
        </fieldset>
      )}
      <p className="field-hint">Dla plików MP3 wymagany profil z próbką głosu. Profil bez próbki: głos reportera zostałby zmieniony.</p>
    </section>
  )
}

interface RetentionProps {
  config: JobConfig
  retention: Retention | undefined
  error?: string | null
  onChange: Change
}

const UNITS: { value: RetentionUnit; label: string }[] = [
  { value: 's', label: 'sekundy' },
  { value: 'min', label: 'minuty' },
  { value: 'h', label: 'godziny' },
  { value: 'd', label: 'dni' },
]

export function RetentionSection({ config, retention, error, onChange }: RetentionProps) {
  const range = retention ? `Od ${retentionRange(retention).slice(3)}. ` : ''
  return (
    <section className="panel" aria-labelledby="sekcja-retencja">
      <h2 id="sekcja-retencja">Retencja oryginału w sejfie</h2>
      <div className="retention">
        <Field
          label="Okres przechowywania"
          hint={`${range}Liczona od zatwierdzenia wyniku przez redaktora. Po upływie: trwałe usunięcie klucza i danych, odzyskanie oryginału niemożliwe.`}
          error={error}
        >
          {(control) => (
            <input
              className="input retention-value"
              type="number"
              min={1}
              step={1}
              inputMode="numeric"
              value={config.retentionValue}
              onChange={(event) => onChange({ retentionValue: event.target.value })}
              {...control}
            />
          )}
        </Field>
        <Select
          label="Jednostka"
          value={config.retentionUnit}
          options={UNITS}
          onChange={(retentionUnit) => onChange({ retentionUnit })}
        />
      </div>
    </section>
  )
}
