"""Modele bazy danych. Import tego pakietu rejestruje wszystkie tabele w Base.metadata."""

from app.models.user import Role, User

__all__ = ["Role", "User"]
