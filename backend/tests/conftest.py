import os

# Moduły aplikacji (np. app.worker) czytają konfigurację przy imporcie.
os.environ.setdefault("VELUM_DATABASE_URL", "postgresql+psycopg://velum:velum@127.0.0.1:5432/velum")
os.environ.setdefault("VELUM_REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ.setdefault("VELUM_SECRET_KEY", "dGVzdG93eS1rbHVjei0zMi1iYWp0eS0xMjM0NTY3ODk=")
