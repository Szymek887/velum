# M1: rdzeń backendu — konta, logowanie z 2FA, role, dziennik audytu — plan implementacji

> **Dla agentów:** wymagany sub-skill: superpowers:subagent-driven-development (zalecany) lub superpowers:executing-plans. Kroki używają checkboxów (`- [ ]`) do śledzenia postępu.

**Cel:** bezpieczne konta użytkowników: logowanie hasłem i kodem TOTP z blokadą konta, cztery role sprawdzane po stronie serwera, zarządzanie kontami przez administratora z wymuszoną zmianą hasła i konfiguracją 2FA przy pierwszym logowaniu, wygasanie sesji i niemodyfikowalny dziennik audytu.

**Architektura:** synchroniczny SQLAlchemy 2.0 na PostgreSQL z migracjami Alembic (tabele `users` i `audit_log`), sesje po stronie serwera w Redis (losowy token w ciasteczku `HttpOnly`, w Redis tylko jego skrót SHA-256), logowanie dwuetapowe: hasło daje sesję częściową, dopiero kod TOTP daje pełną sesję z nowym tokenem. Uprawnienia sprawdza zależność FastAPI `require_roles`, która przy każdym żądaniu wczytuje użytkownika z bazy. Sekret TOTP jest szyfrowany AES-256-GCM kluczem z `VELUM_SECRET_KEY`. Dziennik audytu chroni wyzwalacz w bazie, który odrzuca `UPDATE` i `DELETE`.

**Tech stack:** FastAPI, SQLAlchemy 2.0, psycopg 3, Alembic, argon2-cffi (Argon2id), pyotp (RFC 6238), cryptography (AES-256-GCM), redis-py, pytest, testcontainers (PostgreSQL, Redis).

**Specyfikacja:** dokumentacja wymagań zespołu (poza repo): WF-01–WF-04, WF-43, NF-11, NF-12, NF-15, rozdz. 7.1 (encje `User`, `AuditLog`), testy T-01, T-02, T-21, T-29 (część dotycząca logowania). Roadmapa: `docs/plans/2026-12-04-roadmapa.md`.

**Pokrycie testów akceptacyjnych:** T-01 i T-21 w całości; T-02 dla endpointów administracyjnych (właściwy scenariusz „Operator zatwierdza zadanie → 403” wymaga endpointu zatwierdzania z M3/M6); T-29 w części logowania i zarządzania kontami.

**Decyzja zakresu:** roadmapa przypisuje do M1 „model danych z rozdz. 7.1”. Ten plan tworzy tylko tabele `users` i `audit_log`; pozostałe encje powstają w kamieniach, które ich używają (M2: `VaultEntry`, M3: `Job`, …), żeby nie migrować nieużywanych tabel.

## Ograniczenia globalne

- Role (WF-02): `operator`, `redaktor`, `admin`, `iod` (wartości enum jak w rozdz. 7.1).
- Logowanie (WF-01): login + hasło, potem 6-cyfrowy kod TOTP; po **5** nieudanych próbach (hasło lub kod) konto blokowane na **15 minut**.
- Sesja (WF-04): wygasa po **30 minutach** braku aktywności; sesja częściowa (przed kodem TOTP lub w trakcie pierwszego logowania) żyje **5 minut**.
- Hasła (NF-11): skrót Argon2id (`argon2-cffi`, parametry domyślne biblioteki); długość **12–128** znaków, bez reguł składu (OWASP ASVS 2.1). Hasło tymczasowe: `secrets.token_urlsafe(12)`.
- TOTP (NF-11): RFC 6238, 6 cyfr, okres 30 s, tolerancja ±1 okres (`valid_window=1`), wydawca `Velum`; ten sam kod nie może być użyty dwa razy (ochrona przed powtórzeniem).
- 100% kont z aktywnym 2FA (NF-11): nie istnieje żaden endpoint wyłączający 2FA; pełna sesja wymaga potwierdzonego TOTP.
- Brak uprawnień → **403**, brak sesji → **401** (NF-12).
- Dziennik audytu (WF-43, NF-15): tylko dopisywanie, odczyt dla `admin` i `iod`; bez danych osobowych w `details`; edycja z poziomu aplikacji niemożliwa.
- Komunikaty API po polsku (NF-17).
- Ciasteczko sesji: nazwa `velum_session`, `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/api`.
- Loginy zapisywane małymi literami i unikalne.
- Czas zawsze w UTC (`datetime` ze strefą); kod pobiera czas wyłącznie przez `app.clock.utcnow()`.
- Każdy kod Pythona przechodzi `ruff check` i `ruff format --check`; małe commity w formacie Conventional Commits na gałęzi `feat/m1-auth`.

## Przegląd ryzyk

1. **Równoległe nieudane logowania omijają limit 5 prób** → licznik zwiększany pod blokadą wiersza (`SELECT … FOR UPDATE`). Test sekwencyjny w Task 6; blokada wiersza wymagana w implementacji.
2. **Powtórne użycie przechwyconego kodu TOTP w tym samym oknie** → zapamiętany ostatni użyty krok czasu (`totp_last_step`), kod z krokiem ≤ zapamiętanemu odrzucany. Test w Task 3 i Task 6.
3. **Fiksacja sesji: token sprzed 2FA działa jak pełny** → po podaniu kodu stary token jest usuwany i wydawany nowy. Test w Task 6.
4. **Zablokowany lub zdegradowany użytkownik zachowuje uprawnienia w trwającej sesji** → `current_user` wczytuje użytkownika z bazy przy każdym żądaniu i odrzuca nieaktywnych. Test w Task 8.
5. **Rozpoznawanie istniejących loginów po odpowiedzi** → nieznany login i złe hasło dają ten sam kod i komunikat, a dla nieznanego loginu weryfikowany jest skrót-atrapa (podobny czas odpowiedzi). Test w Task 6.

---

### Task 1: baza danych, migracje i infrastruktura testów

**Pliki:**
- Utwórz: `backend/app/clock.py`, `backend/app/db.py`, `backend/alembic.ini`, `backend/migrations/env.py`, `backend/migrations/script.py.mako`, `backend/migrations/versions/` (pusty), `backend/tests/test_db.py`
- Zmień: `backend/pyproject.toml` (zależności `alembic`, `argon2-cffi`, `pyotp`, `cryptography`), `pyproject.toml` (grupa dev: `testcontainers[postgres,redis]`), `backend/app/config.py`, `backend/tests/conftest.py`

**Interfejsy:**
- Produkuje:
  - `app.clock.utcnow() -> datetime` (UTC ze strefą).
  - `app.config.Settings`: nowe pola `secret_key: str` (base64 z 32 bajtów, wymagane), `enable_docs: bool = False`.
  - `app.db.Base` (`DeclarativeBase`), `app.db.get_engine() -> Engine` (cache, z `Settings.database_url`), `app.db.get_db() -> Iterator[Session]` (zależność FastAPI: sesja, `commit` po sukcesie, `rollback` po wyjątku).
  - Alembic: `migrations/env.py` bierze URL z `Settings.database_url` i metadane z `app.db.Base` (import `app.models`).
  - Fikstury w `conftest.py`: `postgres_url` (sesyjna, `PostgresContainer("postgres:16-alpine")`, uruchamia `alembic upgrade head`), `redis_url` (sesyjna, `RedisContainer("redis:7-alpine")`), `db` (`Session`; przed testem `TRUNCATE users, audit_log RESTART IDENTITY CASCADE`), `redis_client` (przed testem `FLUSHDB`), `frozen_clock` (podmienia `app.clock.utcnow` na zegar ustawiany w teście: `frozen_clock.now`, `frozen_clock.advance(timedelta)`). Kontenery startują tylko w testach, które ich używają.
  - Domyślne zmienne testowe w `conftest.py`: dodać `VELUM_SECRET_KEY` (stały klucz testowy).

- [ ] **Krok 1:** test `test_migrations_create_schema(postgres_url)`: po `alembic upgrade head` tabela `alembic_version` istnieje (`sqlalchemy.inspect(engine).has_table("alembic_version")`).
- [ ] **Krok 2:** `uv run pytest backend/tests/test_db.py -q` → FAIL (brak konfiguracji Alembic).
- [ ] **Krok 3:** implementacja `clock.py`, `db.py`, konfiguracji Alembic i fikstur. `alembic.ini` w `backend/`, `script_location = migrations`; fikstura uruchamia Alembic przez `alembic.command.upgrade(Config("backend/alembic.ini"), "head")` z nadpisanym URL.
- [ ] **Krok 4:** test → PASS; `uv run pytest -q` → wszystkie przechodzą.
- [ ] **Krok 5:** commity: `build(backend): dodaj zależności bazy, kryptografii i testcontainers`, `feat(backend): dodaj zegar i warstwę bazy danych`, `build(backend): skonfiguruj migracje Alembic`, `test(backend): dodaj fikstury PostgreSQL i Redis`.

### Task 2: modele `User` i `AuditLog` z migracją

**Pliki:**
- Utwórz: `backend/app/models/__init__.py`, `backend/app/models/user.py`, `backend/app/models/audit.py`, `backend/migrations/versions/0001_users_audit_log.py`, `backend/tests/test_models.py`

**Interfejsy:**
- Konsumuje: `app.db.Base`, `app.clock.utcnow`.
- Produkuje:
  - `app.models.Role(StrEnum)`: `OPERATOR = "operator"`, `REDAKTOR = "redaktor"`, `ADMIN = "admin"`, `IOD = "iod"`.
  - `app.models.User` (tabela `users`): `id: int`, `login: str` (unikalny, `CHECK (login = lower(login))`), `password_hash: str`, `totp_secret: bytes | None` (zaszyfrowany), `totp_confirmed: bool = False`, `totp_last_step: int | None`, `role: Role` (PostgreSQL enum `role`), `active: bool = True`, `must_change_password: bool = True`, `failed_attempts: int = 0`, `locked_until: datetime | None`, `created_at: datetime`.
  - `app.models.AuditLog` (tabela `audit_log`): `id: int`, `user_id: int | None` (FK `users.id`, `ON DELETE RESTRICT`), `action: str`, `object_type: str | None`, `object_id: str | None`, `details: dict` (JSONB, domyślnie `{}`), `ip: str | None`, `created_at: datetime` (indeks).
  - Migracja `0001` tworzy obie tabele oraz funkcję i wyzwalacz:

```sql
CREATE FUNCTION audit_log_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Dziennik audytu nie może być modyfikowany';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER audit_log_no_modify BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
```

- [ ] **Krok 1:** testy (`db`):
  - `test_login_must_be_unique` → drugi `User` z tym samym loginem: `IntegrityError`.
  - `test_login_must_be_lowercase` → `User(login="Admin")`: `IntegrityError`.
  - `test_audit_log_rejects_update` → `UPDATE audit_log SET action='x'`: `DBAPIError` z komunikatem zawierającym „nie może być modyfikowany”.
  - `test_audit_log_rejects_delete` → analogicznie dla `DELETE`.
  - `test_migration_matches_models` → `alembic.autogenerate.compare_metadata` na świeżej bazie zwraca pustą listę.
- [ ] **Krok 2:** `uv run pytest backend/tests/test_models.py -q` → FAIL.
- [ ] **Krok 3:** modele i migracja (migracja pisana ręcznie, z `downgrade` usuwającym wyzwalacz, funkcję, tabele i typ `role`).
- [ ] **Krok 4:** testy → PASS; `uv run pytest -q` zielone.
- [ ] **Krok 5:** commity: `feat(backend): dodaj model użytkownika i ról`, `feat(backend): dodaj model dziennika audytu`, `feat(backend): dodaj migrację z wyzwalaczem chroniącym dziennik audytu`.

### Task 3: prymitywy bezpieczeństwa

**Pliki:**
- Utwórz: `backend/app/security/__init__.py`, `backend/app/security/passwords.py`, `backend/app/security/totp.py`, `backend/app/security/fields.py`, `backend/tests/test_security.py`

**Interfejsy:**
- Konsumuje: `Settings.secret_key`, `app.clock.utcnow`.
- Produkuje:
  - `passwords.hash_password(password: str) -> str` (Argon2id), `passwords.verify_password(password_hash: str, password: str) -> bool`, `passwords.needs_rehash(password_hash: str) -> bool`, `passwords.DUMMY_HASH: str` (skrót losowego hasła do weryfikacji nieznanych loginów), `passwords.validate_new_password(password: str) -> None` — rzuca `ValueError("Hasło musi mieć od 12 do 128 znaków")`, `passwords.generate_temporary_password() -> str`.
  - `totp.new_secret() -> str` (base32), `totp.provisioning_uri(secret: str, login: str) -> str` (wydawca `Velum`), `totp.verify(secret: str, code: str, last_step: int | None) -> int | None` — zwraca krok czasu użytego kodu albo `None`, gdy kod błędny, ma zły format (nie 6 cyfr) lub jego krok ≤ `last_step`. Czas z `app.clock.utcnow()`.
  - `fields.encrypt(plaintext: str) -> bytes`, `fields.decrypt(token: bytes) -> str` — AES-256-GCM, 12-bajtowy losowy nonce doklejony na początku, klucz z `Settings.secret_key` (base64 → 32 bajty; inna długość → `ValueError`).

- [ ] **Krok 1:** testy:
  - `test_password_hash_uses_argon2id` → `hash_password("x"*12).startswith("$argon2id$")`.
  - `test_verify_password_accepts_correct_and_rejects_wrong`.
  - `test_validate_new_password_rejects_too_short_and_too_long` → 11 i 129 znaków: `ValueError`; 12 i 128: brak wyjątku.
  - `test_totp_accepts_current_code_and_returns_step` (`frozen_clock`, kod z `pyotp.TOTP(secret).at(now)`).
  - `test_totp_accepts_previous_period` (kod z `now - 30 s`).
  - `test_totp_rejects_code_two_periods_old` (kod z `now - 60 s`).
  - `test_totp_rejects_replayed_code` → drugi `verify` z `last_step` = wynik pierwszego zwraca `None`.
  - `test_totp_rejects_malformed_code` → `"12345"`, `"abcdef"`: `None`.
  - `test_field_encryption_roundtrip` i `test_field_encryption_uses_random_nonce` (dwa szyfrogramy tego samego tekstu różne).
  - `test_field_decryption_rejects_tampered_ciphertext` → zmieniony bajt: `cryptography.exceptions.InvalidTag`.
- [ ] **Krok 2:** `uv run pytest backend/tests/test_security.py -q` → FAIL.
- [ ] **Krok 3:** implementacja.
- [ ] **Krok 4:** testy → PASS.
- [ ] **Krok 5:** commity: `feat(security): dodaj haszowanie haseł Argon2id`, `feat(security): dodaj weryfikację TOTP z ochroną przed powtórzeniem`, `feat(security): dodaj szyfrowanie pól AES-256-GCM`.

### Task 4: zapis zdarzeń audytu

**Pliki:**
- Utwórz: `backend/app/audit.py`, `backend/tests/test_audit.py`

**Interfejsy:**
- Konsumuje: `app.models.AuditLog`.
- Produkuje:
  - `app.audit.Action(StrEnum)`: `LOGIN_SUCCESS = "auth.login_success"`, `LOGIN_FAILED = "auth.login_failed"`, `ACCOUNT_LOCKED = "auth.account_locked"`, `LOGOUT = "auth.logout"`, `PASSWORD_CHANGED = "auth.password_changed"`, `TOTP_CONFIGURED = "auth.totp_configured"`, `USER_CREATED = "user.created"`, `USER_UPDATED = "user.updated"`, `USER_TOTP_RESET = "user.totp_reset"`.
  - `app.audit.record(db: Session, action: Action, *, user_id: int | None, ip: str | None, object_type: str | None = None, object_id: str | int | None = None, details: dict | None = None) -> AuditLog` — dodaje wpis do sesji (`flush`, bez `commit`; wpis zatwierdza się razem z operacją, której dotyczy).

- [ ] **Krok 1:** testy: `test_record_persists_event_with_fields` (po `commit` wiersz ma podane pola, `object_id` zapisany jako tekst), `test_record_is_rolled_back_with_operation` (po `rollback` brak wiersza).
- [ ] **Krok 2:** → FAIL. **Krok 3:** implementacja. **Krok 4:** → PASS.
- [ ] **Krok 5:** commit: `feat(backend): dodaj zapis zdarzeń w dzienniku audytu`.

### Task 5: sesje w Redis i kontrola dostępu

**Pliki:**
- Utwórz: `backend/app/sessions.py`, `backend/app/deps.py`, `backend/tests/test_sessions.py`, `backend/tests/test_deps.py`

**Interfejsy:**
- Konsumuje: `Settings.redis_url`, `app.clock.utcnow`, `app.db.get_db`, `app.models.User`, `app.models.Role`.
- Produkuje:
  - `app.sessions.Stage(StrEnum)`: `TOTP = "totp"` (hasło poprawne, czeka na kod), `SETUP = "setup"` (pierwsze logowanie: zmiana hasła lub konfiguracja TOTP), `FULL = "full"`.
  - `app.sessions.SessionData` (dataclass): `user_id: int`, `stage: Stage`, `created_at: datetime`, `last_seen: datetime`.
  - `app.sessions.SessionStore(redis: Redis)`: `create(user_id: int, stage: Stage) -> str` (token `secrets.token_urlsafe(32)`; klucz `session:<sha256(token)>`), `get(token: str) -> SessionData | None` (zwraca `None` i usuwa sesję, gdy `utcnow() - last_seen` > 30 min dla `FULL` lub > 5 min dla `TOTP`/`SETUP`; inaczej aktualizuje `last_seen`), `destroy(token: str) -> None`, `destroy_all_for_user(user_id: int) -> None` (indeks `user_sessions:<id>`). TTL w Redis = limit bezczynności, jako zabezpieczenie.
  - `app.sessions.IDLE_TIMEOUT = timedelta(minutes=30)`, `PARTIAL_TIMEOUT = timedelta(minutes=5)`, `COOKIE_NAME = "velum_session"`.
  - `app.deps.get_session_store() -> SessionStore`, `app.deps.client_ip(request: Request) -> str | None`, `app.deps.current_session(request, store) -> tuple[str, SessionData]` (401 `"Wymagane zalogowanie"` bez ważnej sesji), `app.deps.current_user(...) -> User` (wymaga `Stage.FULL`; użytkownik wczytany z bazy; nieaktywny → sesja usunięta i 401), `app.deps.require_roles(*roles: Role) -> Callable[..., User]` (inna rola → 403 `"Brak uprawnień"`).

- [ ] **Krok 1:** testy `test_sessions.py` (`redis_client`, `frozen_clock`): `test_get_returns_created_session`, `test_full_session_expires_after_30_minutes_idle` (29 min → jest, kolejne 31 min bez aktywności → `None`), `test_activity_extends_full_session` (co 20 min przez 2 h → wciąż ważna), `test_partial_session_expires_after_5_minutes`, `test_destroy_all_for_user_removes_every_session`, `test_redis_stores_only_token_hash` (żaden klucz w Redis nie zawiera tokenu).
- [ ] **Krok 2:** testy `test_deps.py` na małej aplikacji testowej z endpointem chronionym `require_roles(Role.ADMIN)`: brak ciasteczka → 401; sesja `TOTP` → 401; rola `operator` → 403; rola `admin` → 200.
- [ ] **Krok 3:** → FAIL. **Krok 4:** implementacja. **Krok 5:** → PASS, `uv run pytest -q` zielone.
- [ ] **Krok 6:** commity: `feat(backend): dodaj sesje po stronie serwera w Redis`, `feat(backend): dodaj zależności uwierzytelniania i kontroli ról`.

### Task 6: logowanie z hasłem i kodem TOTP

**Pliki:**
- Utwórz: `backend/app/api/__init__.py`, `backend/app/api/auth.py`, `backend/tests/factories.py`, `backend/tests/test_auth_login.py`
- Zmień: `backend/app/main.py` (rejestracja routera)

**Interfejsy:**
- Konsumuje: Task 2–5.
- Produkuje:
  - `tests.factories.make_user(db, *, login: str, role: Role, password: str = "poprawne-haslo-123", totp_secret: str | None = <stały base32>, must_change_password: bool = False, active: bool = True) -> User` (z `totp_confirmed = totp_secret is not None`).
  - `app.api.auth.next_step(user: User) -> Literal["change_password", "setup_totp", "totp"]`.
  - `POST /api/auth/login` `{login, password}` (login porównywany po `strip().lower()`):
    - konto zablokowane (`locked_until > now`) → 423 `{"detail": "Konto zablokowane", "locked_until": "<UTC, ISO 8601>"}`, bez sprawdzania hasła;
    - nieznany login lub złe hasło → 401 `{"detail": "Nieprawidłowy login lub hasło"}`; dla istniejącego konta `failed_attempts += 1` pod `SELECT … FOR UPDATE`; przy 5. próbie `locked_until = now + 15 min`, `failed_attempts = 0`, wpis `ACCOUNT_LOCKED`; każda porażka → wpis `LOGIN_FAILED` (z `user_id`, gdy konto istnieje; login nieznanego konta nie trafia do `details`);
    - konto nieaktywne → 401 jak przy złym haśle;
    - sukces → ciasteczko z sesją `Stage.TOTP` (gdy `next_step == "totp"`) albo `Stage.SETUP`; odpowiedź 200 `{"next": next_step(user)}`; hasło z `needs_rehash` przeliczane.
  - `POST /api/auth/totp` `{code}` (wymaga sesji `TOTP`): zły kod → 401 `{"detail": "Nieprawidłowy kod"}`, liczy się do limitu 5 prób; dobry kod → zapis `totp_last_step`, `failed_attempts = 0`, stara sesja usunięta, nowe ciasteczko z sesją `FULL`, wpis `LOGIN_SUCCESS`, 200 `{"login", "role"}`.
  - `POST /api/auth/logout` → usuwa sesję i ciasteczko, wpis `LOGOUT`, 204.
  - `GET /api/auth/me` (`current_user`) → 200 `{"id", "login", "role"}`.

- [ ] **Krok 1:** testy (`TestClient(create_app(), base_url="https://testserver")`, nadpisane `get_db` i `get_session_store`):
  - `test_login_with_password_then_totp_grants_full_session` (T-01): `/me` → 401 po haśle, 200 po kodzie.
  - `test_wrong_totp_is_rejected_then_correct_accepted` (T-01).
  - `test_replayed_totp_code_is_rejected`: ten sam kod w drugim logowaniu → 401.
  - `test_password_session_token_is_replaced_after_totp`: stare ciasteczko po kodzie → `/me` 401.
  - `test_unknown_login_and_wrong_password_return_same_response`: identyczny status i treść.
  - `test_fifth_failed_attempt_locks_account_for_15_minutes` (`frozen_clock`): 5 × złe hasło → szóste z poprawnym hasłem 423; po 15 min i 1 s → 200.
  - `test_failed_totp_attempts_count_towards_lockout`.
  - `test_successful_login_resets_failed_attempts`.
  - `test_inactive_user_cannot_log_in`.
  - `test_login_events_are_audited`: po udanym logowaniu i jednej porażce w `audit_log` są `auth.login_failed` i `auth.login_success` z adresem IP.
  - `test_session_cookie_flags`: nagłówek `set-cookie` zawiera `HttpOnly`, `Secure`, `SameSite=strict`, `Path=/api`.
  - `test_logout_ends_session`.
- [ ] **Krok 2:** → FAIL. **Krok 3:** implementacja. **Krok 4:** → PASS, `uv run pytest -q` zielone.
- [ ] **Krok 5:** commity: `test(backend): dodaj fabrykę użytkowników do testów`, `feat(auth): dodaj logowanie hasłem z blokadą konta`, `feat(auth): dodaj drugi etap logowania kodem TOTP`, `feat(auth): dodaj wylogowanie i endpoint /me`.

### Task 7: pierwsze logowanie — zmiana hasła i konfiguracja 2FA

**Pliki:**
- Zmień: `backend/app/api/auth.py`
- Utwórz: `backend/tests/test_auth_first_login.py`

**Interfejsy:**
- Produkuje (wszystkie wymagają sesji `SETUP`):
  - `POST /api/auth/password` `{current_password, new_password}`: złe obecne hasło → 401 (liczy się do limitu prób); nowe hasło niezgodne z `validate_new_password` → 422 z komunikatem; nowe = obecne → 422 `"Nowe hasło musi różnić się od obecnego"`; sukces → `must_change_password = False`, wpis `PASSWORD_CHANGED`, 200 `{"next": next_step(user)}`.
  - `POST /api/auth/totp/setup`: gdy `must_change_password` → 409 `"Najpierw zmień hasło"`; gdy TOTP już potwierdzony → 409; inaczej nowy sekret (zaszyfrowany w `totp_secret`, `totp_confirmed = False`), 200 `{"secret", "otpauth_uri"}`.
  - `POST /api/auth/totp/confirm` `{code}`: kod sprawdzany względem nowego sekretu; zły → 401; dobry → `totp_confirmed = True`, `totp_last_step`, wpis `TOTP_CONFIGURED`, rotacja sesji do `FULL`, 200 `{"login", "role"}`.

- [ ] **Krok 1:** testy:
  - `test_first_login_requires_password_change_and_totp_setup` (T-21): użytkownik z hasłem tymczasowym i bez TOTP → `login` daje `next = change_password`; `/me` → 401; po zmianie hasła `next = setup_totp`; po `setup` i `confirm` `/me` → 200.
  - `test_totp_setup_refused_before_password_change` → 409.
  - `test_new_password_too_short_is_rejected` → 422.
  - `test_new_password_must_differ_from_current` → 422.
  - `test_setup_endpoints_require_setup_session`: pełna sesja lub brak sesji → 401.
  - `test_totp_secret_is_stored_encrypted`: kolumna `totp_secret` nie zawiera sekretu w postaci jawnej.
- [ ] **Krok 2:** → FAIL. **Krok 3:** implementacja. **Krok 4:** → PASS.
- [ ] **Krok 5:** commity: `feat(auth): dodaj wymuszoną zmianę hasła przy pierwszym logowaniu`, `feat(auth): dodaj konfigurację TOTP przy pierwszym logowaniu`.

### Task 8: zarządzanie kontami przez administratora

**Pliki:**
- Utwórz: `backend/app/api/users.py`, `backend/tests/test_users_api.py`
- Zmień: `backend/app/main.py`

**Interfejsy:**
- Konsumuje: `require_roles(Role.ADMIN)`, `SessionStore.destroy_all_for_user`, `audit.record`.
- Produkuje (wszystko tylko dla `admin`):
  - `POST /api/users` `{login, role}` → 201 `{"id", "login", "role", "temporary_password"}` (hasło tymczasowe zwracane tylko w tej odpowiedzi; konto z `must_change_password = True`, bez TOTP); login zajęty → 409 `"Login jest już zajęty"`; login spoza `^[a-z0-9._-]{3,64}$` po zamianie na małe litery → 422; wpis `USER_CREATED` (`details`: `{"role": ...}`).
  - `GET /api/users` → 200 lista `{"id", "login", "role", "active", "totp_confirmed", "locked_until"}`, sortowana po `id`.
  - `PATCH /api/users/{id}` `{role?, active?}` → 200 obiekt użytkownika; administrator nie może odebrać sobie roli `admin` ani zablokować siebie → 409 `"Nie można zmienić własnej roli ani zablokować własnego konta"`; nieznane `id` → 404; zmiana roli lub dezaktywacja usuwa wszystkie sesje użytkownika; wpis `USER_UPDATED` (`details`: zmienione pola, stare i nowe wartości).
  - `POST /api/users/{id}/reset-2fa` → 200; `totp_secret = None`, `totp_confirmed = False`, `totp_last_step = None`, sesje użytkownika usunięte, wpis `USER_TOTP_RESET`; przy kolejnym logowaniu `next = setup_totp`.
  - `POST /api/users/{id}/reset-password` → 200 `{"temporary_password"}`; `must_change_password = True`, sesje usunięte, wpis `USER_UPDATED` z `{"password_reset": true}` (potrzebne, gdy użytkownik zapomni hasła; WF-03 mówi o haśle tymczasowym).

- [ ] **Krok 1:** testy:
  - `test_admin_creates_account_with_temporary_password` (T-21: nowy operator loguje się hasłem tymczasowym i dostaje `next = change_password`).
  - `test_operator_cannot_manage_users` (T-02 dla endpointów administracyjnych): `POST /api/users` jako `operator` → 403; jako `redaktor` i `iod` → 403.
  - `test_duplicate_login_is_rejected` (także różniący się wielkością liter).
  - `test_role_change_takes_effect_in_existing_session`: redaktor zalogowany, admin zmienia mu rolę → kolejne żądanie redaktora 401 (sesje usunięte).
  - `test_deactivated_user_session_is_rejected`.
  - `test_admin_cannot_demote_or_deactivate_self`.
  - `test_reset_2fa_forces_totp_setup_on_next_login`.
  - `test_reset_password_forces_change_on_next_login`.
  - `test_user_management_is_audited`: po utworzeniu, zmianie roli i resecie 2FA trzy wpisy z `user_id` administratora, `object_type = "user"` i `object_id` konta; żaden wpis nie zawiera hasła tymczasowego.
- [ ] **Krok 2:** → FAIL. **Krok 3:** implementacja. **Krok 4:** → PASS.
- [ ] **Krok 5:** commity: `feat(users): dodaj zakładanie kont przez administratora`, `feat(users): dodaj listę i edycję kont`, `feat(users): dodaj reset 2FA i hasła`.

### Task 9: odczyt dziennika audytu i pierwszy administrator

**Pliki:**
- Utwórz: `backend/app/api/audit.py`, `backend/app/cli.py`, `backend/tests/test_audit_api.py`, `backend/tests/test_cli.py`
- Zmień: `backend/app/main.py`

**Interfejsy:**
- Produkuje:
  - `GET /api/audit?limit=&offset=&action=&user_id=` (role `admin`, `iod`) → 200 `{"items": [{"id", "user_id", "action", "object_type", "object_id", "details", "ip", "created_at"}], "total"}`, od najnowszych; `limit` domyślnie 50, maks. 200 (więcej → 422).
  - Brak metod modyfikujących `/api/audit` (`PUT`, `PATCH`, `DELETE` → 405).
  - CLI: `python -m app.cli create-admin <login>` — tworzy konto `admin` z hasłem tymczasowym, wypisuje hasło na stdout, wpis `USER_CREATED` z `user_id = None` i `details = {"role": "admin", "source": "cli"}`; login zajęty → kod wyjścia 1 i komunikat na stderr. Funkcja testowalna: `app.cli.create_admin(db: Session, login: str) -> str` (zwraca hasło).

- [ ] **Krok 1:** testy:
  - `test_admin_and_iod_can_read_audit_log`, `test_operator_and_redaktor_cannot_read_audit_log` (403).
  - `test_audit_log_is_newest_first_and_paginated`.
  - `test_audit_log_filters_by_action`.
  - `test_audit_log_cannot_be_modified_via_api` (NF-15): `DELETE /api/audit`, `PUT /api/audit` → 405.
  - `test_limit_above_200_is_rejected` → 422.
  - `test_create_admin_creates_account_requiring_setup` i `test_create_admin_rejects_existing_login`.
- [ ] **Krok 2:** → FAIL. **Krok 3:** implementacja. **Krok 4:** → PASS.
- [ ] **Krok 5:** commity: `feat(audit): dodaj odczyt dziennika audytu dla administratora i IOD`, `feat(backend): dodaj polecenie tworzenia pierwszego administratora`.

### Task 10: wdrożenie i utwardzenie

**Pliki:**
- Zmień: `backend/app/main.py`, `backend/tests/test_health_api.py`, `deploy/backend.Dockerfile`, `deploy/Caddyfile`, `docker-compose.yml`, `.env.example`, `README.md`
- Utwórz: `backend/tests/test_app_config.py`

**Interfejsy:**
- Produkuje: dokumentacja API pod `/api/docs` tylko przy `VELUM_ENABLE_DOCS=true`; migracje uruchamiane przy starcie backendu; prawdziwy adres IP klienta w audycie.

- [ ] **Krok 1:** testy:
  - `test_docs_disabled_by_default` (`/api/docs` → 404) i `test_docs_enabled_by_setting` (200).
  - `test_ready_returns_503_when_redis_down` (uwaga odłożona z przeglądu M0).
- [ ] **Krok 2:** `test_docs_disabled_by_default` → FAIL (FastAPI domyślnie publikuje dokumentację); `test_ready_returns_503_when_redis_down` przechodzi od razu, bo dokumentuje istniejące zachowanie z M0 (test charakteryzujący, a nie nowa funkcja). Implementacja w `create_app()`, → PASS.
- [ ] **Krok 3:** `deploy/backend.Dockerfile`: polecenie startowe `sh -c "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"` (port 8000 nie jest publikowany na hoście, więc nagłówki przychodzą tylko od Caddy).
- [ ] **Krok 4:** `deploy/Caddyfile`: nagłówek `Strict-Transport-Security "max-age=31536000"`; dopasowanie `handle /api*` zamiast `/api/*`.
- [ ] **Krok 5:** `docker-compose.yml` i `.env.example`: `VELUM_SECRET_KEY: ${VELUM_SECRET_KEY:?Ustaw VELUM_SECRET_KEY w pliku .env}` dla `backend` i `worker`; w `.env.example` puste `VELUM_SECRET_KEY=` z poleceniem generowania: `python -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"`.
- [ ] **Krok 6:** `README.md`: wygenerowanie klucza, utworzenie pierwszego administratora (`docker compose exec backend python -m app.cli create-admin admin`), uwaga, że zmiana `POSTGRES_PASSWORD` po pierwszym starcie wymaga zmiany hasła w bazie lub `docker compose down -v`.
- [ ] **Krok 7:** weryfikacja na działającym stosie (`docker compose up -d --build`):
  - `docker compose exec backend python -m app.cli create-admin admin` wypisuje hasło;
  - logowanie przez `curl -k` (`/api/auth/login` → `{"next":"change_password"}`), zmiana hasła, `totp/setup`, kod z `pyotp` w kontenerze, `totp/confirm` → 200; `GET /api/audit` zwraca wpisy z adresem IP klienta (nie adresem kontenera Caddy);
  - `curl -skI https://localhost/` zawiera `strict-transport-security`;
  - `curl -sk https://localhost/api/docs` → 404.
- [ ] **Krok 8:** commity: `feat(backend): wyłącz dokumentację API domyślnie`, `test(backend): dodaj test gotowości przy niedostępnym Redis`, `build: uruchamiaj migracje i przekazuj adres klienta z proxy`, `build(web): dodaj HSTS i popraw dopasowanie /api`, `build: dodaj klucz szyfrowania do konfiguracji`, `docs: opisz klucz, pierwszego administratora i zmianę hasła bazy`.
