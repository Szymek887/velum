/** Teksty interfejsu w jednym miejscu (NF-17): jednolite słownictwo na wszystkich ekranach. */

import type {
  AudioRedaction,
  Category,
  JobStatus,
  Language,
  MaskStyle,
  Role,
  TrackCategory,
} from './api/types'

export const APP_NAME = 'Velum'

export const STATUS: Record<JobStatus, string> = {
  w_kolejce: 'W kolejce',
  analiza: 'Analiza',
  do_przegladu: 'Do przeglądu',
  zatwierdzone: 'Zatwierdzone',
  odrzucone: 'Odrzucone',
  eksport: 'Eksport',
  gotowe: 'Gotowe',
  blad: 'Błąd',
  wygasle: 'Wygasłe',
}

/** Zadania, których stan zmienia się bez udziału użytkownika (odpytywanie postępu). */
export const ACTIVE_STATUSES: JobStatus[] = ['w_kolejce', 'analiza', 'zatwierdzone', 'eksport']

export const ROLE: Record<Role, string> = {
  operator: 'operator',
  redaktor: 'redaktor',
  admin: 'administrator',
  iod: 'inspektor ochrony danych',
}

export const ROLES = Object.keys(ROLE) as Role[]

export const CATEGORY: Record<Category, string> = {
  twarze: 'Twarze',
  tekst: 'Tekst',
  glos: 'Głos',
}

export const TRACK_CATEGORY: Record<TrackCategory, string> = {
  twarz: 'Twarz',
  tablica: 'Tablica',
  tekst: 'Tekst',
  recznie: 'Ręcznie',
}

export const LANGUAGE: Record<Language, string> = {
  auto: 'Wykryj automatycznie',
  pl: 'Polski',
  en: 'Angielski',
}

export const MASK_STYLE: Record<MaskStyle, string> = {
  wypelnienie: 'Wypełnienie',
  pikselizacja: 'Pikselizacja',
}

export const AUDIO_REDACTION: Record<AudioRedaction, string> = {
  bip: 'Bip',
  cisza: 'Cisza',
}

export const AUDIT_ACTION: Record<string, string> = {
  'auth.login_success': 'Logowanie',
  'auth.login_failed': 'Nieudane logowanie',
  'auth.account_locked': 'Blokada konta',
  'auth.logout': 'Wylogowanie',
  'auth.password_changed': 'Zmiana hasła',
  'auth.totp_configured': 'Konfiguracja 2FA',
  'user.created': 'Utworzenie konta',
  'user.updated': 'Zmiana konta',
  'user.totp_reset': 'Reset 2FA',
  'settings.updated': 'Zmiana ustawień',
  'job.expired': 'Wygaśnięcie zadania',
  'vault.shredded': 'Zniszczenie klucza',
  'upload.created': 'Rozpoczęcie wysyłki',
  'upload.rejected': 'Odrzucenie pliku',
  'upload.deleted': 'Usunięcie wysyłki',
  'job.created': 'Utworzenie zadania',
  'job.analyzed': 'Koniec analizy',
  'job.failed': 'Błąd zadania',
  'job.approved': 'Zatwierdzenie',
  'job.rejected': 'Odrzucenie',
  'job.exported': 'Eksport wyniku',
  'result.downloaded': 'Pobranie wyniku',
  'result.subtitles_downloaded': 'Pobranie napisów',
  'result.deleted': 'Usunięcie wyniku',
  'reporter.created': 'Utworzenie profilu reportera',
  'reporter.deleted': 'Usunięcie profilu reportera',
  'reporter.voice_set': 'Próbka głosu reportera',
  'review.analysis_viewed': 'Odczyt analizy',
  'review.original_viewed': 'Odtworzenie oryginału',
  'review.track_updated': 'Korekta maski',
  'review.track_added': 'Dodanie maski',
  'review.track_deleted': 'Usunięcie maski',
  'review.segment_updated': 'Korekta transkrypcji',
}

export const T = {
  skipLink: 'Przejdź do treści',
  logout: 'Wyloguj',
  sessionExpired: 'Sesja wygasła. Zaloguj się ponownie.',
  forbidden: 'Nie masz uprawnień do tej części systemu.',
  notFound: 'Nie ma takiej strony.',
  loading: 'Wczytywanie…',
  retry: 'Spróbuj ponownie',
  cancel: 'Anuluj',
  confirm: 'Potwierdź',
  save: 'Zapisz',
  close: 'Zamknij',
  themeLight: 'Jasny motyw',
  themeDark: 'Ciemny motyw',
  nav: {
    label: 'Menu główne',
    jobs: 'Zadania',
    newJob: 'Nowe zadanie',
    reporters: 'Reporterzy',
    users: 'Użytkownicy',
    retention: 'Retencja',
    audit: 'Dziennik audytu',
  },
}
