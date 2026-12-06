# M2: sejf oryginałów i retencja danych — plan implementacji

> **Dla agentów:** wymagany sub-skill: superpowers:subagent-driven-development (zalecany) lub superpowers:executing-plans. Kroki używają checkboxów (`- [ ]`) do śledzenia postępu.

**Cel:** oryginały i dane pośrednie zadań są zapisywane na dysku wyłącznie w postaci zaszyfrowanej AES-256-GCM z osobnym kluczem dla każdego zadania. Po upływie retencji, liczonej od zatwierdzenia wyniku (lub zakończenia transmisji), albo po 7 dniach bez przeglądu dane są trwale usuwane przez zniszczenie klucza (crypto-shredding). Administrator ustala domyślną i maksymalną retencję.

**Architektura:**
- **Hierarchia kluczy.** Klucz główny jest czytany z pliku montowanego jako Docker secret, czyli poza wolumenem danych. Z niego HKDF wyprowadza klucze do konkretnych celów: szyfrowanie pól w bazie oraz opakowywanie kluczy zadań.
- **Klucz zadania.** Każde zadanie ma losowy klucz 256-bitowy, przechowywany w `VaultEntry` wyłącznie w postaci opakowanej (AES-256-GCM, z identyfikatorem zadania jako AAD).
- **Pliki.** Są szyfrowane strumieniowo, w porcjach po 1 MiB. Każda porcja ma własny tag GCM, a ostatnia jest oznaczona, więc wykrywane jest zarówno obcięcie pliku, jak i zmiana kolejności porcji.
- **Usuwanie danych.** Harmonogram Celery beat co 30 s znajduje zadania po terminie, usuwa klucz w bazie (od tej chwili danych nie da się odczytać), a potem pliki.

**Tech stack:** cryptography (AES-256-GCM, HKDF-SHA256), SQLAlchemy + Alembic, Celery beat, Docker secrets, pytest z testcontainers.

**Specyfikacja:** dokumentacja wymagań zespołu (poza repo).
- **Wymagania:** WF-10, WF-34, WF-37, WF-38, WF-39, NF-10, NF-14.
- **Rozdziały:** 7.1 (encje `Job` i `VaultEntry`), 7.2 (warunki sterujące retencją), 10 (komponent 4 „Sejf i retencja”).
- **Testy akceptacyjne:** T-16, T-18, T-27, T-30.
- **Wcześniejsze dokumenty:** roadmapa `docs/plans/2026-12-04-roadmapa.md` i uwagi odłożone z przeglądu M1 (wersjonowanie i powiązanie szyfrowania pól, ochrona CSRF).

## Decyzje zakresu i odstępstwa od specyfikacji

- **Encja `Job` powstaje w M2 w wersji minimalnej**, bo retencja liczy się od zdarzeń zadania.
  - Pola teraz: `id`, `owner_id`, `type`, `status`, `retention_s`, `key_id`, `created_at`, `analyzed_at`, `approved_at`, `ended_at`, `expires_at`.
  - Pola dotyczące mediów i konfiguracji dochodzą w M3.
  - Endpointy tworzenia, zatwierdzania i odrzucania zadań też są w M3/M6. W M2 te przejścia istnieją jako funkcje usługi z testami.
- **`VaultEntry` ma jeden wiersz na zadanie** (klucz główny `job_id`), z polami z rozdz. 7.1:
  - `encrypted_blob_path`, `iv`, `auth_tag` opisują oryginał: `iv` to losowy prefiks nonce, a `auth_tag` to tag ostatniej porcji;
  - `wrapped_key` to opakowany klucz zadania;
  - `algorithm` ma stałą wartość `AES-256-GCM`;
  - `expires_at` jest kopiowany z zadania.
  - Dane pośrednie są szyfrowane tym samym kluczem zadania, więc usunięcie wiersza `VaultEntry` czyni nieczytelne wszystko naraz.
- **`Job.key_id`** zawiera identyfikator wersji klucza głównego, którym opakowano klucz zadania (`master-v1`). Umożliwi to późniejszą rotację klucza głównego.
- **Ustawienia retencji (WF-39)** trafiają do jednowierszowej tabeli `system_settings`.
- **Odrzucenie zadania (WF-27) uruchamia retencję tak samo jak zatwierdzenie.** Specyfikacja nie mówi, co dzieje się z danymi odrzuconego zadania, a dane osobowe nie mogą zostać w systemie bez końca (rozdz. 1.4).
- **`VELUM_SECRET_KEY` z M1 zostaje zastąpiony plikiem klucza głównego** (NF-10: klucz poza dyskiem z danymi). Zmienia się też format zaszyfrowanych pól.
  - Środowiska deweloperskie z M1 trzeba wyczyścić (`docker compose down -v`) albo zresetować 2FA kont.
  - Produkcyjnych danych jeszcze nie ma.
- **Szyfrowanie profili reporterów (NF-10)** powstanie razem z profilami w M4 i użyje `fields`/`KeyProvider` z tego planu.
- **Odzyskiwanie oryginału (T-18: „wniosek o odzyskanie niemożliwy”)** to M7. W M2 warunek sprawdzamy pośrednio: po usunięciu `VaultEntry` odczyt oryginału jest niemożliwy.
- **Uwagi z przeglądu M1 realizowane w tym planie:**
  - szyfrowanie pól z bajtem wersji, kluczem wyprowadzonym przez HKDF i AAD wiążącym szyfrogram z wierszem i kolumną;
  - ochrona przed CSRF przez sprawdzanie nagłówka `Origin`.

## Ograniczenia globalne

- **Szyfrowanie (WF-34, NF-10):**
  - AES-256-GCM z biblioteki `cryptography`, osobny losowy klucz 32-bajtowy dla każdego zadania;
  - klucz główny ma 32 bajty zakodowane w base64, w pliku wskazanym przez `VELUM_MASTER_KEY_FILE` (Docker secret `/run/secrets/velum_master_key`);
  - klucz główny nie jest nigdy zapisywany w bazie ani na wolumenie danych.
- **Niezaszyfrowane dane istnieją tylko w pamięci procesu** (rozdz. 7.2). Szyfrowanie strumieniowe nie tworzy plików tymczasowych z jawną treścią.
- **Retencja (WF-10, WF-39, rozdz. 7.2):**
  - zakres od **5 s do 604 800 s** (7 dni);
  - `retention_s` zadania mieści się w przedziale od 5 do maksimum administratora, a maksimum administratora nie przekracza 604 800;
  - `expires_at = approved_at` (albo `ended_at` dla transmisji, albo czas odrzucenia) `+ retention_s`.
- **Usuwanie (WF-37, WF-38, NF-14):**
  - harmonogram co **30 s**;
  - dane usunięte najpóźniej **1 min** po upływie retencji;
  - zadanie w stanie `do_przegladu` dłużej niż **7 dni** od `analyzed_at` przechodzi w `wygasle`, a jego dane są usuwane;
  - zostają: plik wynikowy, statystyki i dziennik audytu.
- **Każde usunięcie danych trafia do dziennika audytu** (WF-43), bez danych osobowych.
- **Statusy zadania (rozdz. 7.1):** `w_kolejce`, `analiza`, `do_przegladu`, `zatwierdzone`, `odrzucone`, `eksport`, `gotowe`, `blad`, `wygasle`.
- **Typy zadania:** `plik`, `transmisja`.
- **Komunikaty po polsku.** Ruff (`check` i `format --check`) bez błędów. Małe commity w formacie Conventional Commits na gałęzi `feat/m2-sejf`. W łańcuchach poleceń zawsze `set -o pipefail`.

## Przegląd ryzyk

1. **Awaria w połowie usuwania danych** (klucz usunięty, pliki zostały, albo odwrotnie). Kolejność jest stała: najpierw `commit` usunięcia `VaultEntry` (crypto-shredding), potem pliki. Katalogi sejfu bez `VaultEntry` są sprzątane w każdym przebiegu. Test w Task 8.
2. **Dwa przebiegi harmonogramu naraz** (np. podwójny beat po restarcie). Zadania wybierane z `FOR UPDATE SKIP LOCKED`, każde w osobnej transakcji, a operacja jest idempotentna. Test w Task 8.
3. **Obcięty lub podmieniony plik sejfu odczytany jako poprawny.** Ostatnia porcja ma znacznik, nonce zawiera numer porcji, a AAD wiąże plik z zadaniem i nazwą. Testy w Task 3.
4. **Szyfrogram pola przeniesiony do innego wiersza** (np. `totp_secret` innego użytkownika). AAD zawiera nazwę kolumny i identyfikator wiersza. Test w Task 2.
5. **Administrator obniża maksymalną retencję poniżej domyślnej.** Walidacja `5 ≤ domyślna ≤ maksymalna ≤ 604 800`. Zadania już utworzone zachowują swoją retencję, bo zmiana nie działa wstecz. Test w Task 6.

---

### Task 1: klucz główny i wyprowadzanie kluczy

**Pliki:**
- Utwórz: `backend/app/crypto/__init__.py`, `backend/app/crypto/keys.py`, `backend/tests/test_keys.py`
- Zmień: `backend/app/config.py` (nowe `master_key_file: Path`, `data_dir: Path = Path("/data")`, `public_origin: str = "https://localhost"`; `secret_key` zostaje do Task 2), `backend/tests/conftest.py` (plik klucza zapisany w katalogu tymczasowym przy imporcie `conftest.py`, ustawiane `VELUM_MASTER_KEY_FILE` i `VELUM_DATA_DIR`)

**Interfejsy:**
- Produkuje:
  - `app.crypto.keys.MASTER_KEY_ID = "master-v1"`.
  - `app.crypto.keys.KeyProvider(master_key: bytes, key_id: str = MASTER_KEY_ID)`, gdzie `len(master_key) != 32` rzuca `ValueError("Klucz główny musi mieć 32 bajty")`.
    - `derive(purpose: str) -> bytes`: HKDF-SHA256, 32 bajty, `salt=None`, `info=f"velum:{key_id}:{purpose}".encode()`.
    - `wrap(data_key: bytes, job_id: uuid.UUID) -> bytes`: `nonce(12) || AESGCM(derive("vault-kek")).encrypt(nonce, data_key, aad=job_id.bytes)`.
    - `unwrap(wrapped: bytes, job_id: uuid.UUID) -> bytes`: przy złym zadaniu lub uszkodzeniu rzuca `cryptography.exceptions.InvalidTag`.
  - `app.crypto.keys.load_master_key(path: Path) -> bytes`: czyta base64, ignoruje białe znaki. Brak pliku rzuca `RuntimeError("Brak pliku klucza głównego: <ścieżka>")`.
  - `app.crypto.keys.get_key_provider() -> KeyProvider` (cache, z `Settings.master_key_file`).

- [x] **Krok 1:** testy:
  - `test_derive_is_deterministic_and_purpose_specific`: ten sam cel daje ten sam klucz; `"fields"` ≠ `"vault-kek"`; inny `key_id` daje inny klucz.
  - `test_wrap_roundtrip`.
  - `test_unwrap_with_other_job_id_fails`: `InvalidTag`.
  - `test_master_key_must_be_32_bytes`.
  - `test_load_master_key_reads_base64_file` oraz `test_load_master_key_missing_file_raises`.
- [x] **Krok 2:** `uv run pytest backend/tests/test_keys.py -q` → FAIL.
- [x] **Krok 3:** implementacja, zmiana `Settings` i fikstur.
- [x] **Krok 4:** `uv run pytest -q` → PASS (cały zestaw, bo `secret_key` jeszcze istnieje).
- [x] **Krok 5:** commit: `feat(crypto): dodaj klucz główny z wyprowadzaniem kluczy HKDF i opakowywaniem kluczy zadań`.

### Task 2: szyfrowanie pól w wersji 1 z powiązaniem kontekstu

**Pliki:**
- Zmień: `backend/app/security/fields.py`, `backend/app/api/auth.py`, `backend/tests/factories.py`, `backend/tests/test_security.py`

**Interfejsy:**
- Konsumuje: `get_key_provider().derive("fields")`.
- Produkuje:
  - `fields.encrypt(plaintext: str, context: str) -> bytes`: `b"\x01" || nonce(12) || ciphertext`, z `aad = context.encode()`.
  - `fields.decrypt(token: bytes, context: str) -> str`: nieznana wersja rzuca `ValueError("Nieobsługiwana wersja szyfrogramu")`, a zły kontekst lub uszkodzenie `InvalidTag`.
  - `fields.totp_context(user_id: int) -> str` zwraca `f"users.totp_secret:{user_id}"`. Używają go `auth.py` (setup, confirm, totp) i fabryka testowa. Fabryka najpierw zapisuje użytkownika (`flush`), żeby znać `id`, a dopiero potem szyfruje.

- [x] **Krok 1:** testy w `test_security.py`. Usuń testy klucza `VELUM_SECRET_KEY`, a dotychczasowe testy szyfrowania pól dostosuj do sygnatury z `context`. Dodaj:
  - `test_field_ciphertext_starts_with_version_byte`;
  - `test_field_decryption_with_other_context_fails`: szyfrogram użytkownika 1 odszyfrowany z kontekstem użytkownika 2 daje `InvalidTag`;
  - `test_field_decryption_rejects_unknown_version`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja i aktualizacja wywołań; usunięcie `Settings.secret_key` i `VELUM_SECRET_KEY` z `conftest.py`.
- [x] **Krok 4:** `uv run pytest -q`, cały zestaw → PASS.
- [x] **Krok 5:** commit: `feat(security): wersjonuj szyfrowanie pól i wiąż je z wierszem`.

### Task 3: strumieniowe szyfrowanie plików

**Pliki:**
- Utwórz: `backend/app/vault/__init__.py`, `backend/app/vault/stream.py`, `backend/tests/test_vault_stream.py`

**Interfejsy:**
- Produkuje:
  - `stream.CHUNK_SIZE = 1024 * 1024`, `stream.MAGIC = b"VLM1"`.
  - **Format pliku:** `MAGIC(4) || prefix(7) || porcje`.
    - Porcja: `AESGCM.encrypt(nonce, chunk, aad)` o długości `len(chunk) + 16`.
    - Nonce: `prefix(7) || counter(4, big-endian) || last(1: 0x00 lub 0x01)`.
    - AAD: `aad_base || counter(4, big-endian)`.
    - Plik pusty to jedna pusta porcja z `last = 1`.
  - `stream.encrypt_stream(key: bytes, aad_base: bytes, src: BinaryIO, dst: BinaryIO) -> tuple[bytes, bytes]`: zwraca `(prefix, tag_ostatniej_porcji)`. Czyta `src` porcjami i nigdy nie trzyma całego pliku w pamięci.
  - `stream.decrypt_stream(key: bytes, aad_base: bytes, src: BinaryIO) -> Iterator[bytes]`: zwraca porcje jawnego tekstu.
    - Brak porcji z `last = 1`, dane po niej lub zły nagłówek rzucają `stream.VaultFormatError` (dziedziczy po `ValueError`).
    - Uszkodzenie lub zła kolejność porcji rzuca `InvalidTag`.
  - `stream.aad_for(job_id: uuid.UUID, name: str) -> bytes` zwraca `job_id.bytes + name.encode()`.

- [x] **Krok 1:** testy:
  - `test_roundtrip_sizes`, sparametryzowany rozmiarami `0`, `1`, `CHUNK_SIZE - 1`, `CHUNK_SIZE`, `CHUNK_SIZE + 1`, `3 * CHUNK_SIZE + 5`;
  - `test_ciphertext_does_not_contain_plaintext`;
  - `test_truncated_file_is_rejected`: obcięta ostatnia porcja daje `VaultFormatError` lub `InvalidTag`, a usunięta cała ostatnia porcja daje `VaultFormatError`;
  - `test_reordered_chunks_are_rejected`: `InvalidTag`;
  - `test_wrong_aad_is_rejected`: `InvalidTag`;
  - `test_bad_magic_is_rejected`: `VaultFormatError`;
  - `test_same_data_twice_gives_different_ciphertext`, bo prefiks jest losowy.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commit: `feat(vault): dodaj strumieniowe szyfrowanie plików AES-256-GCM`.

### Task 4: modele `Job`, `VaultEntry`, `SystemSettings` i migracja

**Pliki:**
- Utwórz: `backend/app/models/job.py`, `backend/app/models/vault.py`, `backend/app/models/settings.py`, `backend/migrations/versions/0002_jobs_vault_settings.py`, `backend/tests/test_models_vault.py`
- Zmień: `backend/app/models/__init__.py`

**Interfejsy:**
- Produkuje:
  - `JobType(StrEnum)`: `PLIK = "plik"`, `TRANSMISJA = "transmisja"`.
  - `JobStatus(StrEnum)`: wartości z „Ograniczeń globalnych” (`W_KOLEJCE = "w_kolejce"`, …, `WYGASLE = "wygasle"`).
  - `RETENTION_MIN_S = 5`, `RETENTION_MAX_S = 604_800`. Wszystkie trzy enumy i stałe są eksportowane z `app.models`.
  - Tabela `jobs` (model `Job`):
    - `id: uuid.UUID` (PK, `uuid4`), `owner_id: int` (FK `users.id`, `RESTRICT`, indeks), `type: JobType`, `status: JobStatus` (domyślnie `W_KOLEJCE`, indeks);
    - `retention_s: int` (`CHECK retention_s BETWEEN 5 AND 604800`), `key_id: str` (domyślnie `MASTER_KEY_ID`);
    - `created_at: datetime`, `analyzed_at`, `approved_at`, `ended_at`, `expires_at: datetime | None` (indeks na `expires_at`).
  - Tabela `vault_entries` (model `VaultEntry`):
    - `job_id: uuid.UUID` (PK, FK `jobs.id`, `ON DELETE CASCADE`), `encrypted_blob_path: str | None`;
    - `iv: bytes | None`, `auth_tag: bytes | None`, `wrapped_key: bytes`;
    - `algorithm: str` (domyślnie `"AES-256-GCM"`, `CHECK algorithm = 'AES-256-GCM'`), `expires_at: datetime | None`, `created_at: datetime`.
  - Tabela `system_settings` (model `SystemSettings`):
    - `id: int` (`CHECK id = 1`), `default_retention_s: int`, `max_retention_s: int`, `updated_at: datetime`;
    - `CHECK 5 <= default_retention_s AND default_retention_s <= max_retention_s AND max_retention_s <= 604800`.
  - Migracja `0002`:
    - tworzy trzy tabele i typy enum `job_type` oraz `job_status`;
    - wstawia wiersz `system_settings` z `default_retention_s = 259200` (3 dni, jak w przykładzie z rozdz. 7.1) i `max_retention_s = 604800`;
    - `downgrade` odwraca wszystko.

- [x] **Krok 1:** testy:
  - `test_job_retention_bounds_enforced_by_database`: 4 i 604 801 dają `IntegrityError`, a 5 i 604 800 przechodzą;
  - `test_vault_entry_algorithm_is_fixed`;
  - `test_settings_row_seeded_by_migration`: 259 200 i 604 800;
  - `test_settings_default_cannot_exceed_max`: `IntegrityError`;
  - `test_settings_single_row`: drugi wiersz daje `IntegrityError`;
  - `test_migration_matches_models` (przenieść z `test_models.py` do wspólnego miejsca albo uruchomić ponownie, bo obejmuje teraz nowe tabele).
  - **Uwaga:** fikstura `db` robi `TRUNCATE` wszystkich tabel, więc czyści też wiersz ustawień. Fikstura ma po `TRUNCATE` ponownie wstawić wiersz domyślny z wartościami z migracji. Stałe `DEFAULT_RETENTION_S = 259_200` w `app.models.settings` są używane przez migrację i fiksturę.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS, `uv run pytest -q` zielone.
- [x] **Krok 5:** commity: `feat(backend): dodaj minimalny model zadania`, `feat(vault): dodaj model wpisu sejfu`, `feat(backend): dodaj ustawienia systemowe retencji`, `feat(backend): dodaj migrację zadań, sejfu i ustawień`.

### Task 5: usługa sejfu

**Pliki:**
- Utwórz: `backend/app/vault/service.py`, `backend/tests/test_vault_service.py`
- Zmień: `backend/tests/factories.py` (`make_job(db, *, owner: User, status: JobStatus = JobStatus.W_KOLEJCE, retention_s: int = 259_200, job_type: JobType = JobType.PLIK, **times) -> Job`)

**Interfejsy:**
- Konsumuje: `KeyProvider.wrap/unwrap`, `stream.encrypt_stream/decrypt_stream/aad_for`, `VaultEntry`, `Settings.data_dir`.
- Produkuje `app.vault.service.Vault(db: Session, keys: KeyProvider, root: Path)` z katalogiem zadania `root / "vault" / str(job_id)`:
  - `create(job: Job) -> VaultEntry`: losowy klucz zadania z `os.urandom(32)`, opakowany i zapisany w `VaultEntry`, z `job.key_id = keys.key_id`. Drugi `create` dla tego samego zadania rzuca `ValueError("Sejf zadania już istnieje")`. Bez `commit`.
  - `write_original(job_id, src: BinaryIO) -> VaultEntry`: szyfruje do `original.enc` (plik zapisywany jako `original.enc.part`, potem `os.replace`), ustawia `encrypted_blob_path` (względem `root`), `iv` (prefiks) i `auth_tag`.
  - `open_original(job_id) -> Iterator[bytes]`.
  - `write_blob(job_id, name: str, src: BinaryIO) -> None` oraz `read_blob(job_id, name: str) -> Iterator[bytes]` dla danych pośrednich. `name` musi pasować do `^[a-z0-9_-]{1,64}$`, inaczej `ValueError`, żeby nie dało się wyjść poza katalog zadania.
  - `shred(job_id) -> bool`: usuwa `VaultEntry` i robi `commit` (od tej chwili danych nie da się odczytać), potem `shutil.rmtree` katalogu zadania. Błąd usuwania plików jest logowany bez przerywania, a pliki sprząta `sweep_orphans`. Zwraca `False`, gdy wpisu nie było.
  - `sweep_orphans(min_age_s: float = ORPHAN_MIN_AGE_S) -> int`: usuwa katalogi w `root / "vault"`, dla których nie istnieje `VaultEntry`, i zwraca ich liczbę. **Zmiana w trakcie realizacji:** usuwane są tylko katalogi starsze niż `ORPHAN_MIN_AGE_S = 3600` s, bo katalog bez wpisu może należeć do zadania, którego `VaultEntry` nie został jeszcze zatwierdzony w innej transakcji. `retention.sweep` przyjmuje ten sam próg jako `orphan_min_age_s`.
  - Brak `VaultEntry` przy odczycie lub zapisie rzuca `app.vault.service.VaultNotFoundError`.
- Produkuje też `app.vault.service.get_vault(db: Session) -> Vault`.

- [x] **Krok 1:** testy (`db`, `tmp_path`):
  - `test_original_roundtrip`: 2,5 MiB losowych danych;
  - `test_original_on_disk_is_unreadable_without_key` (T-16): plik na dysku nie zawiera fragmentu jawnych danych i zaczyna się od `MAGIC`;
  - `test_each_job_has_its_own_key`: odszyfrowanie pliku zadania A kluczem zadania B daje `InvalidTag`;
  - `test_intermediate_blob_roundtrip` oraz `test_blob_name_cannot_escape_job_directory` (`"../x"` daje `ValueError`);
  - `test_shred_makes_data_unrecoverable`: po `shred` brak wpisu, katalogu i możliwości odczytu (`VaultNotFoundError`);
  - `test_shred_removes_key_even_if_file_deletion_fails`: `shutil.rmtree` podmieniony na rzucający `OSError`, wpis i tak usunięty, a `sweep_orphans()` potem usuwa katalog;
  - `test_no_plaintext_temp_files`: po `write_original` w katalogu zadania jest tylko `original.enc`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `test(backend): dodaj fabrykę zadań`, `feat(vault): dodaj usługę sejfu z kluczem na zadanie`, `feat(vault): dodaj crypto-shredding i sprzątanie osieroconych plików`.

### Task 6: ustawienia retencji (administrator) i walidacja retencji zadania

**Pliki:**
- Utwórz: `backend/app/retention.py`, `backend/app/api/settings.py`, `backend/tests/test_retention_settings.py`
- Zmień: `backend/app/audit.py` (`SETTINGS_UPDATED = "settings.updated"`, `JOB_EXPIRED = "job.expired"`, `VAULT_SHREDDED = "vault.shredded"`), `backend/app/main.py`

**Interfejsy:**
- Produkuje:
  - `retention.get_settings_row(db) -> SystemSettings`.
  - `retention.validate_job_retention(db, retention_s: int) -> int`: przy wartości spoza zakresu rzuca `ValueError(f"Retencja musi wynosić od 5 s do {max_retention_s} s")`. Z tej funkcji skorzysta M3 przy tworzeniu zadania.
  - `GET /api/settings/retention`, dostępne dla każdej zalogowanej roli, bo formularz zadania potrzebuje domyślnej wartości: `{"default_retention_s", "max_retention_s", "min_retention_s": 5, "limit_retention_s": 604800}`.
  - `PUT /api/settings/retention` (tylko `admin`) z treścią `{default_retention_s, max_retention_s}`:
    - przy naruszeniu `5 ≤ default ≤ max ≤ 604800` → 422 `"Retencja: 5 s ≤ domyślna ≤ maksymalna ≤ 604800 s"`;
    - przy sukcesie wpis `SETTINGS_UPDATED` ze starymi i nowymi wartościami, odpowiedź 200 jak w GET.

- [x] **Krok 1:** testy:
  - `test_admin_updates_retention_settings`, z wpisem w audycie;
  - `test_non_admin_cannot_update_retention_settings`: 403 dla `operator`, `redaktor`, `iod`;
  - `test_any_logged_in_role_reads_retention_settings`;
  - `test_invalid_settings_rejected`: `default > max`, `max > 604800`, `default < 5`, każde → 422;
  - `test_job_retention_validated_against_admin_maximum` (T-27): administrator ustawia maksimum 3 dni, a potem `validate_job_retention` dla 7 dni i dla 2 s rzuca `ValueError` z komunikatem „od 5 s do 259200 s”, a 3 dni przechodzą.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(retention): dodaj walidację retencji zadania`, `feat(settings): dodaj ustawienia retencji dla administratora`.

### Task 7: przejścia zadania wyznaczające termin usunięcia

**Pliki:**
- Utwórz: `backend/app/jobs.py`, `backend/tests/test_jobs_lifecycle.py`

**Interfejsy:**
- Produkuje funkcje w `app/jobs.py`; każda modyfikuje obiekt bez `commit` i rzuca `ValueError("Niedozwolona zmiana stanu zadania")` przy niedozwolonym stanie wejściowym:
  - `mark_analyzed(job)`: `ANALIZA` → `DO_PRZEGLADU`, ustawia `analyzed_at = now`.
  - `approve(job)`: tylko z `DO_PRZEGLADU` → `ZATWIERDZONE`, ustawia `approved_at = now` i `expires_at = now + retention_s`.
  - `reject(job)`: tylko z `DO_PRZEGLADU` → `ODRZUCONE`, ustawia `expires_at = now + retention_s` (decyzja zakresu).
  - `end_stream(job)`: tylko dla `TRANSMISJA`, ustawia `ended_at = now` i `expires_at = now + retention_s`.
  - `expire_unreviewed(job)`: `DO_PRZEGLADU` → `WYGASLE`, ustawia `expires_at = now`.
  - Każda funkcja ustawiająca `expires_at` kopiuje go do `VaultEntry.expires_at`, jeśli wpis istnieje.

- [x] **Krok 1:** testy (`frozen_clock`):
  - `test_approve_starts_retention_from_approval`: `analyzed_at` = t0, zatwierdzenie w t0 + 2 h, `expires_at` = t0 + 2 h + `retention_s`, a `VaultEntry.expires_at` jest takie samo;
  - `test_reject_starts_retention`;
  - `test_end_stream_starts_retention_from_end`;
  - `test_approve_requires_review_state`: z `W_KOLEJCE` → `ValueError`;
  - `test_end_stream_rejects_file_job`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commit: `feat(jobs): dodaj przejścia zadania wyznaczające termin usunięcia danych`.

### Task 8: harmonogram usuwania danych

**Pliki:**
- Zmień: `backend/app/retention.py`, `backend/app/worker.py`
- Utwórz: `backend/app/tasks.py`, `backend/tests/test_retention_sweep.py`

**Interfejsy:**
- Konsumuje: `Vault.shred`, `Vault.sweep_orphans`, `jobs.expire_unreviewed`, `audit.record`.
- Produkuje:
  - `retention.REVIEW_TIMEOUT = timedelta(days=7)`, `retention.SWEEP_INTERVAL_S = 30`.
  - `retention.PURGE_HOOKS: list[Callable[[Session, uuid.UUID], None]]`: rejestr funkcji usuwających dane pośrednie z bazy. M4 dopisze ścieżki obiektów (`Track`), a M5 transkrypcję (`SpeechSegment`). W M2 lista jest pusta.
  - `retention.sweep(db: Session, vault: Vault) -> SweepReport`, gdzie `SweepReport` to dataclass `expired_reviews: int`, `shredded: int`, `orphans_removed: int`:
    1. zadania `DO_PRZEGLADU` z `analyzed_at <= now - 7 dni` przechodzą przez `expire_unreviewed`, z wpisem `JOB_EXPIRED`;
    2. dla każdego zadania z istniejącym `VaultEntry` i `expires_at <= now` uruchamia `PURGE_HOOKS`, potem `vault.shred`, z wpisem `VAULT_SHREDDED` (`details`: `{"reason": "retention"}` albo `{"reason": "review_timeout"}`);
    3. wywołuje `vault.sweep_orphans()`.
    - Zadania są wybierane `with_for_update(skip_locked=True)`, każde przetwarzane w osobnej transakcji.
  - `app.tasks.retention_sweep()`: zadanie Celery `velum.retention.sweep`, otwiera `Session(get_engine())` i woła `sweep`.
  - `celery_app.conf.beat_schedule = {"retention-sweep": {"task": "velum.retention.sweep", "schedule": 30.0}}`, `celery_app.conf.include = ["app.tasks"]`.

- [x] **Krok 1:** testy (`db`, `frozen_clock`, `tmp_path`):
  - `test_data_deleted_within_a_minute_after_5_second_retention` (T-18): zatwierdzenie z retencją 5 s, `sweep` w t + 4 s nie usuwa, `sweep` w t + 35 s usuwa klucz, plik i katalog; `Job` i jego status zostają;
  - `test_data_kept_until_7_day_retention_ends` (T-18): retencja 604 800 s, `sweep` w t + 6 dni 23 h nic nie usuwa, w t + 7 dni + 30 s usuwa;
  - `test_unreviewed_job_expires_after_7_days` (T-30): `DO_PRZEGLADU`, `analyzed_at` = t; `sweep` w t + 7 dni − 1 s nic nie zmienia; w t + 7 dni + 30 s status `wygasle` i dane usunięte;
  - `test_purge_hooks_run_before_shredding`: hook testowy zapisuje wywołanie z `job_id`;
  - `test_sweep_is_idempotent`: drugi przebieg nic nie usuwa i nie dodaje wpisów audytu;
  - `test_deletions_are_audited_without_personal_data`: `vault.shredded` z `object_type = "job"` i `object_id = str(job.id)`;
  - `test_beat_schedules_sweep_every_30_seconds`;
  - `test_concurrent_sweeps_do_not_double_process`: dwie sesje, pierwsza blokuje wiersz zadania (`FOR UPDATE`), druga uruchamia `sweep` i pomija to zadanie (`shredded == 0`).
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS, `uv run pytest -q` zielone.
- [x] **Krok 5:** commity: `feat(retention): dodaj usuwanie danych po upływie retencji`, `feat(retention): dodaj wygaszanie zadań bez przeglądu po 7 dniach`, `feat(worker): uruchamiaj usuwanie danych co 30 s`.

### Task 9: ochrona przed CSRF (sprawdzanie `Origin`)

**Pliki:**
- Utwórz: `backend/app/security/origin.py`, `backend/tests/test_origin.py`
- Zmień: `backend/app/main.py`

**Interfejsy:**
- Produkuje middleware `app.security.origin.OriginCheckMiddleware(app, allowed_origin: str)`:
  - dotyczy żądań `POST`, `PUT`, `PATCH`, `DELETE` pod `/api/`;
  - nagłówek `Origin` obecny i różny od `allowed_origin` (porównanie dokładne, także dla `"null"`) daje 403 `{"detail": "Niedozwolone źródło żądania"}`;
  - brak nagłówka jest dozwolony (klienci spoza przeglądarki, np. `curl`), bo przeglądarka zawsze wysyła `Origin` przy żądaniach z innej witryny;
  - rejestrowany w `create_app()` z `Settings.public_origin`.

- [x] **Krok 1:** testy:
  - `test_post_from_foreign_origin_is_rejected`: `Origin: https://evil.example` → 403;
  - `test_null_origin_is_rejected`;
  - `test_post_from_own_origin_is_allowed`: `Origin: https://localhost` → status z endpointu, a nie 403;
  - `test_post_without_origin_is_allowed`;
  - `test_get_from_foreign_origin_is_not_blocked`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS. Klient testowy z `conftest.py` nie wysyła `Origin`, więc pozostałe testy przechodzą bez zmian.
- [x] **Krok 5:** commit: `feat(security): odrzucaj żądania zmieniające stan z obcego Origin`.

### Task 10: wdrożenie — klucz główny jako secret, wolumen danych, harmonogram

**Pliki:**
- Zmień: `docker-compose.yml`, `.env.example`, `.gitignore`, `.github/workflows/ci.yml`, `README.md`

**Interfejsy:**
- Produkuje:
  - secret `velum_master_key` (`file: ./secrets/master.key`) dla `backend` i `worker`;
  - `VELUM_MASTER_KEY_FILE=/run/secrets/velum_master_key` w `x-backend-env`; `VELUM_SECRET_KEY` znika;
  - wolumen `velum-data` montowany jako `/data` w `backend` i `worker` (`sweep` wykonuje worker; `scheduler` tylko wysyła zadania co 30 s, więc nie potrzebuje ani wolumenu, ani klucza, jedynie zmiennych z `x-backend-env`);
  - `VELUM_PUBLIC_ORIGIN=https://${VELUM_DOMAIN:-localhost}`;
  - usługa `scheduler`: obraz `velum-backend:dev`, `pull_policy: never`, polecenie `celery -A app.worker beat --loglevel=info --schedule /tmp/celerybeat-schedule`;
  - `.gitignore`: `secrets/`.

- [x] **Krok 1:** zmiany w compose i `.env.example`. Z `.env.example` znika `VELUM_SECRET_KEY`, a dochodzi komentarz o pliku `secrets/master.key`.
- [x] **Krok 2:** CI (zadanie `docker`) generuje `secrets/master.key` tym samym poleceniem co README, zamiast wpisywać `VELUM_SECRET_KEY` do `.env`.
- [x] **Krok 3:** README:
  - generowanie klucza głównego: `mkdir -p secrets && python -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())" > secrets/master.key`;
  - utrata klucza oznacza utratę wszystkich oryginałów w sejfie i sekretów 2FA;
  - na produkcji plik powinien leżeć na innym nośniku niż dane (NF-10), a uprawnienia muszą pozwalać na odczyt użytkownikowi `velum` (uid 1000) w kontenerze;
  - aktualizacja z M1: `docker compose down -v`.
- [x] **Krok 4:** weryfikacja na działającym stosie (`docker compose down -v`, wygenerowanie klucza, `docker compose up -d --build`):
  - wszystkie usługi `healthy`/`running`, w logach `scheduler` co 30 s wysyłane `velum.retention.sweep`, w logach `worker` jego wykonanie;
  - skrypt w kontenerze `backend` (`docker compose exec backend python - <<'EOF' … EOF`):
    - tworzy użytkownika, zadanie z `retention_s = 5` i sejf z oryginałem 3 MiB, przechodzi `ANALIZA` → `DO_PRZEGLADU` → `approve`, potem `commit`;
    - wypisuje ścieżkę pliku;
    - `grep -c` fragmentu jawnych danych na tym pliku daje `0` (T-16);
  - po ≤ 60 s: brak wiersza `vault_entries`, brak katalogu zadania, w `audit_log` wpis `vault.shredded` (T-18, NF-14);
  - `curl -sk -X POST -H "Origin: https://evil.example" https://localhost/api/auth/logout` → 403.
- [x] **Krok 5:** commity: `build: przenieś klucz główny do Docker secret i dodaj wolumen danych`, `build: dodaj usługę harmonogramu Celery beat`, `ci: generuj klucz główny w CI`, `docs: opisz klucz główny, sejf i retencję`.

---

## Realizacja

### Zmiany względem planu

- **Próg wieku przy sprzątaniu osieroconych katalogów** (`ORPHAN_MIN_AGE_S = 3600` s, Task 5 i 8). Chroni przed usunięciem katalogu zadania, którego `VaultEntry` nie jest jeszcze zatwierdzony. Termin z NF-14 (≤ 1 min) dotyczy zniszczenia klucza, które następuje od razu. Pliki po nieudanym `rmtree` mogą zostać na dysku do godziny, ale są już nieczytelne.
- **Nazwy testów.** Część testów ma inne nazwy niż w planie albo jest sparametryzowana, np. `test_review_transitions_require_review_state` (zamiast `test_approve_requires_review_state`), `test_job_retention_out_of_bounds_rejected_by_database` i `test_job_retention_bounds_accepted_by_database` (zamiast `test_job_retention_bounds_enforced_by_database`), `test_state_change_from_foreign_origin_is_rejected` (zamiast `test_post_from_foreign_origin_is_rejected`, obejmuje wszystkie metody zmieniające stan). `test_migration_matches_models` został w `test_models.py` i obejmuje nowe tabele.
- **Gałąź** to `feat/m2-sejf`, a nie `feat/m2-vault`.

### Weryfikacja (2026-12-06)

- `uv run pytest -q`: 242 testy zielone; `ruff check` i `ruff format --check` bez błędów.
- Działający stos (`docker compose up -d --build` z nowym kluczem głównym):
  - wszystkie usługi `healthy`/`running`; `scheduler` co 30 s wysyła `velum.retention.sweep`, `worker` go wykonuje;
  - zadanie z `retention_s = 5` i oryginałem 3 MiB: plik zaczyna się od `VLM1`, `grep -c` fragmentu jawnych danych daje `0` (T-16);
  - termin usunięcia 11:28:03, usunięcie w przebiegu o 11:28:30: brak wiersza `vault_entries` i katalogu zadania, `Job` ze statusem zostaje, w `audit_log` wpis `vault.shredded` z `{"reason": "retention"}` (T-18, NF-14);
  - `POST /api/auth/logout` z `Origin: https://evil.example` → 403, z `Origin: https://localhost` → 401.

## Do rozważenia później

1. **Częściowy odczyt przy uszkodzonym pliku sejfu (M3+).** `decrypt_stream` zwraca porcje jawnego tekstu na bieżąco, więc uszkodzenie późniejszej porcji wykrywa dopiero po wydaniu wcześniejszych. Kod czytający sejf (np. potok analizy, eksport, odzyskiwanie w M7) nie może przekazywać dalej ani zapisywać wyniku, jeśli odczyt zakończył się wyjątkiem. Wynik trzeba traktować jako ważny dopiero po wyczerpaniu iteratora bez błędu.
2. **Plik sejfu z samym nagłówkiem.** Plik zawierający tylko `MAGIC || prefix`, bez żadnej porcji, daje `InvalidTag` zamiast `VaultFormatError`. Plik jest odrzucany, różni się tylko typ wyjątku. Można dodać jawne sprawdzenie pustej pierwszej porcji i test.
3. **Dokładne porównanie `Origin`.** Wszystkie żądania zmieniające stan, także logowanie, muszą przychodzić dokładnie z `https://${VELUM_DOMAIN}`. Otwarcie aplikacji przez adres IP, inną nazwę hosta albo inny port daje 403. Warto opisać to w README, a jeśli pojawi się potrzeba kilku adresów, rozważyć listę dozwolonych źródeł w `VELUM_PUBLIC_ORIGIN`.
4. **Pliki po nieudanym `rmtree` leżą do godziny** (zob. „Zmiany względem planu”). Jeśli audyt wymaga fizycznego usunięcia plików w ciągu minuty, trzeba ponawiać usuwanie katalogów zadań, których `shred` się nie powiódł, bez czekania na próg wieku (np. znacznik w bazie albo osobna lista).
5. **Rotacja klucza głównego.** `Job.key_id` i `info` w HKDF są przygotowane pod rotację, ale `get_key_provider()` obsługuje jeden klucz. Rotacja wymaga wczytywania kilku kluczy, wyboru po `key_id` przy `unwrap` i przepisania `wrapped_key` oraz zaszyfrowanych pól (szyfrowanie pól nie zapisuje `key_id`, więc potrzebny będzie nowy bajt wersji albo identyfikator klucza w szyfrogramie).
6. **Uprawnienia pliku klucza w Docker secret.** Sekrety z `file:` w Compose są montowane z uprawnieniami z hosta. Plik musi być czytelny dla uid 1000 w kontenerze, co może kłócić się z restrykcyjnym `chmod 600` na hoście. Na produkcji warto rozważyć właściciela pliku `1000` albo Docker Swarm/secrets z `uid`/`mode`.
