"""Polecenia administracyjne: python -m app.cli create-admin <login>."""

import argparse
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.audit import Action
from app.db import get_engine
from app.models import Role, User
from app.security import passwords


def create_admin(db: Session, login: str) -> str:
    """Zakłada konto administratora z hasłem tymczasowym i zwraca to hasło."""
    login = login.strip().lower()
    if db.scalars(select(User.id).where(User.login == login)).first() is not None:
        raise ValueError("Login jest już zajęty")
    temporary_password = passwords.generate_temporary_password()
    user = User(
        login=login,
        role=Role.ADMIN,
        password_hash=passwords.hash_password(temporary_password),
        must_change_password=True,
    )
    db.add(user)
    db.flush()
    audit.record(
        db,
        Action.USER_CREATED,
        user_id=None,
        ip=None,
        object_type="user",
        object_id=user.id,
        details={"role": Role.ADMIN.value, "source": "cli"},
    )
    db.commit()
    return temporary_password


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin", help="utwórz konto administratora")
    create.add_argument("login")
    args = parser.parse_args(argv)

    with Session(get_engine()) as db:
        try:
            password = create_admin(db, args.login)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    print(f"Utworzono administratora {args.login.strip().lower()}.")
    print(f"Hasło tymczasowe (zmień przy pierwszym logowaniu): {password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
