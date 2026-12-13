/** Polskie nazwy działań z dziennika audytu (`app.audit.Action`); nieznane pokazywane wprost. */
export const ACTION_LABEL: Record<string, string> = {
  'auth.login_success': 'Logowanie',
  'auth.login_failed': 'Nieudane logowanie',
  'auth.account_locked': 'Blokada konta po nieudanych próbach',
  'auth.logout': 'Wylogowanie',
  'auth.password_changed': 'Zmiana hasła',
  'auth.totp_configured': 'Konfiguracja 2FA',
  'user.created': 'Utworzenie konta',
  'user.updated': 'Zmiana konta',
  'user.totp_reset': 'Reset 2FA',
  'settings.updated': 'Zmiana ustawień',
  'upload.created': 'Rozpoczęcie wysyłania pliku',
  'upload.rejected': 'Odrzucenie pliku',
  'upload.deleted': 'Usunięcie wysyłanego pliku',
  'job.created': 'Utworzenie zadania',
  'job.analyzed': 'Zakończenie analizy',
  'job.failed': 'Błąd przetwarzania',
  'job.review_opened': 'Otwarcie przeglądu',
  'job.corrected': 'Korekta w przeglądzie',
  'job.approved': 'Zatwierdzenie zadania',
  'job.rejected': 'Odrzucenie zadania',
  'job.exported': 'Eksport wyniku',
  'job.expired': 'Koniec retencji zadania',
  'vault.shredded': 'Trwałe usunięcie z sejfu',
  'result.downloaded': 'Pobranie wyniku',
  'result.subtitles_downloaded': 'Pobranie napisów lub transkrypcji',
  'result.deleted': 'Usunięcie wyniku',
  'reporter.created': 'Utworzenie profilu reportera',
  'reporter.deleted': 'Usunięcie profilu reportera',
  'reporter.voice_set': 'Zapisanie próbki głosu reportera',
}

/** Grupy działań: filtr po prefiksie (`job.` – wszystkie działania na zadaniach). */
export const ACTION_GROUPS: { prefix: string; label: string }[] = [
  { prefix: 'auth.', label: 'Logowanie i hasła' },
  { prefix: 'user.', label: 'Konta' },
  { prefix: 'settings.', label: 'Ustawienia' },
  { prefix: 'upload.', label: 'Wysyłanie plików' },
  { prefix: 'job.', label: 'Zadania' },
  { prefix: 'vault.', label: 'Sejf' },
  { prefix: 'result.', label: 'Wyniki' },
  { prefix: 'reporter.', label: 'Profile reporterów' },
]

export function actionLabel(action: string): string {
  return ACTION_LABEL[action] ?? action
}

export function objectLabel(type: string | null, id: string | null): string {
  if (!type) return '—'
  const short = id && id.length > 12 ? id.slice(0, 8) : id
  switch (type) {
    case 'job':
      return `Zadanie ${short ?? ''}`.trim()
    case 'upload':
      return `Wysyłanie ${short ?? ''}`.trim()
    case 'user':
      return `Konto #${id}`
    case 'reporter':
      return `Profil reportera #${id}`
    case 'settings':
      return id === 'retention' ? 'Ustawienia retencji' : `Ustawienia ${id ?? ''}`.trim()
    default:
      return `${type} ${id ?? ''}`.trim()
  }
}

function value(v: unknown): string {
  return typeof v === 'string' ? v : JSON.stringify(v)
}

/** Szczegóły wpisu: zmiana „stara → nowa” albo wartość. */
export function detailLines(details: Record<string, unknown>): string[] {
  return Object.entries(details).map(([key, v]) => {
    if (v && typeof v === 'object' && 'old' in v && 'new' in v) {
      const change = v as { old: unknown; new: unknown }
      return `${key}: ${value(change.old)} → ${value(change.new)}`
    }
    return `${key}: ${value(v)}`
  })
}
