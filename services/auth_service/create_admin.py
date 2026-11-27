"""Idempotent CLI to bootstrap or update an admin user for Trade One Auth Service."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from dataclasses import dataclass
from typing import Optional, Sequence

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from shared.database import SessionLocal, init_db
from shared.models import User
from shared.security import hash_password

ADMIN_ROLE = "admin"
ENV_USERNAME = "BOOTSTRAP_ADMIN_USERNAME"
ENV_EMAIL = "BOOTSTRAP_ADMIN_EMAIL"
ENV_PASSWORD = "BOOTSTRAP_ADMIN_PASSWORD"
MAX_USERNAME_LEN = 50
MAX_EMAIL_LEN = 100


@dataclass(frozen=True)
class BootstrapResult:
    """Outcome summary returned by :func:`bootstrap_admin` (never contains secrets)."""

    action: str  # "created", "updated", or "unchanged"
    user_id: int
    username: str
    role: str
    password_updated: bool


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for admin bootstrap."""
    parser = argparse.ArgumentParser(
        prog="python -m services.auth_service.create_admin",
        description="Idempotently create or update a Trade One admin user.",
    )
    parser.add_argument(
        "--username",
        help=f"Admin username (fallback: {ENV_USERNAME})",
    )
    parser.add_argument(
        "--email",
        help=f"Optional admin email address (fallback: {ENV_EMAIL})",
    )
    parser.add_argument(
        "--password",
        help=f"Admin password (fallback: {ENV_PASSWORD}; prompted securely if TTY)",
    )
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="Update the user's password if the account already exists",
    )
    return parser


def _is_interactive() -> bool:
    return bool(sys.stdin is not None and sys.stdin.isatty())


def _resolve_username(cli_value: Optional[str]) -> tuple[str, bool]:
    """Resolve username from CLI arg, env var, or interactive prompt."""
    if cli_value is not None:
        username = cli_value.strip()
        if not username:
            raise ValueError("Admin username cannot be empty.")
        prompted = False
    else:
        env_val = os.getenv(ENV_USERNAME, "").strip()
        if env_val:
            username = env_val
            prompted = False
        elif _is_interactive():
            username = input("Admin username: ").strip()
            prompted = True
            if not username:
                raise ValueError("Admin username cannot be empty.")
        else:
            raise ValueError(
                f"Missing admin username. Pass --username, set {ENV_USERNAME}, "
                "or run in an interactive terminal."
            )

    if len(username) > MAX_USERNAME_LEN:
        raise ValueError(f"Admin username cannot exceed {MAX_USERNAME_LEN} characters.")
    return username, prompted


def _resolve_optional_email(cli_value: Optional[str]) -> Optional[str]:
    """Resolve optional email from CLI arg or env var, normalized to lowercase."""
    raw = cli_value if cli_value is not None else os.getenv(ENV_EMAIL)
    if raw is None:
        return None
    cleaned = raw.strip().lower()
    if not cleaned:
        return None
    if len(cleaned) > MAX_EMAIL_LEN:
        raise ValueError(f"Admin email cannot exceed {MAX_EMAIL_LEN} characters.")
    return cleaned


def _resolve_password(cli_value: Optional[str]) -> str:
    """Resolve password from CLI arg, env var, or hidden interactive prompt."""
    if cli_value is not None:
        if cli_value == "":
            raise ValueError("Admin password cannot be empty.")
        return cli_value

    env_val = os.getenv(ENV_PASSWORD, "")
    if env_val:
        return env_val

    if _is_interactive():
        password = getpass.getpass("Admin password: ")
        if not password:
            raise ValueError("Admin password cannot be empty.")
        return password

    raise ValueError(
        f"Missing admin password. Pass --password, set {ENV_PASSWORD}, "
        "or run in an interactive terminal."
    )


def bootstrap_admin(
    db: Session,
    username: str,
    password: Optional[str] = None,
    email: Optional[str] = None,
    reset_password: bool = False,
) -> BootstrapResult:
    """Create or idempotently reconcile an admin user in the database."""
    clean_username = username.strip()
    if not clean_username:
        raise ValueError("Admin username cannot be empty.")
    if len(clean_username) > MAX_USERNAME_LEN:
        raise ValueError(f"Admin username cannot exceed {MAX_USERNAME_LEN} characters.")

    clean_email = email.strip().lower() if email and email.strip() else None
    if clean_email and len(clean_email) > MAX_EMAIL_LEN:
        raise ValueError(f"Admin email cannot exceed {MAX_EMAIL_LEN} characters.")

    existing = db.query(User).filter(User.Username == clean_username).first()

    if existing is None:
        if not password:
            raise ValueError("Admin password is required when creating a new user.")
        if clean_email:
            email_owner = db.query(User).filter(User.Email == clean_email).first()
            if email_owner is not None:
                raise ValueError(
                    f"Email '{clean_email}' is already registered to another user."
                )

        new_admin = User(
            FirstName="System",
            LastName="Admin",
            Email=clean_email,
            Username=clean_username,
            PasswordHash=hash_password(password),
            Role=ADMIN_ROLE,
        )
        db.add(new_admin)
        db.commit()
        db.refresh(new_admin)
        return BootstrapResult(
            action="created",
            user_id=new_admin.UserID,
            username=new_admin.Username,
            role=new_admin.Role,
            password_updated=True,
        )

    changed = False
    password_updated = False

    if existing.Role != ADMIN_ROLE:
        existing.Role = ADMIN_ROLE
        changed = True

    if clean_email and not existing.Email:
        email_owner = (
            db.query(User)
            .filter(User.Email == clean_email, User.UserID != existing.UserID)
            .first()
        )
        if email_owner is not None:
            raise ValueError(
                f"Email '{clean_email}' is already registered to another user."
            )
        existing.Email = clean_email
        changed = True

    if reset_password:
        if not password:
            raise ValueError("Admin password is required when --reset-password is set.")
        existing.PasswordHash = hash_password(password)
        changed = True
        password_updated = True

    if changed:
        db.commit()
        db.refresh(existing)
        action = "updated"
    else:
        action = "unchanged"

    return BootstrapResult(
        action=action,
        user_id=existing.UserID,
        username=existing.Username,
        role=existing.Role,
        password_updated=password_updated,
    )


def _format_confirmation(result: BootstrapResult) -> str:
    if result.action == "created":
        return (
            f"Created admin user '{result.username}' "
            f"(id={result.user_id}, role='{result.role}')."
        )
    if result.action == "updated":
        pwd_note = "password reset" if result.password_updated else "password unchanged"
        return (
            f"Updated existing user '{result.username}' "
            f"(id={result.user_id}, role='{result.role}', {pwd_note})."
        )
    return (
        f"Admin user '{result.username}' already exists "
        f"(id={result.user_id}, role='{result.role}'); password unchanged."
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for bootstrapping an admin account."""
    args = build_parser().parse_args(argv)

    db: Optional[Session] = None
    try:
        username, prompted_username = _resolve_username(args.username)
        email = _resolve_optional_email(args.email)

        if args.password is not None and args.password == "":
            raise ValueError("Admin password cannot be empty.")

        init_db()
        db = SessionLocal()

        existing = db.query(User).filter(User.Username == username).first()

        if existing is None and email is None and prompted_username and _is_interactive():
            raw_email = input("Admin email (optional): ").strip().lower()
            if raw_email:
                if len(raw_email) > MAX_EMAIL_LEN:
                    raise ValueError(
                        f"Admin email cannot exceed {MAX_EMAIL_LEN} characters."
                    )
                email = raw_email

        password: Optional[str] = None
        if existing is None or args.reset_password:
            password = _resolve_password(args.password)

        result = bootstrap_admin(
            db=db,
            username=username,
            password=password,
            email=email,
            reset_password=args.reset_password,
        )
        print(_format_confirmation(result))
        return 0
    except (KeyboardInterrupt, EOFError):
        print("\nAborted.", file=sys.stderr)
        return 1
    except (ValueError, SQLAlchemyError) as exc:
        if db is not None:
            db.rollback()
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        if db is not None:
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
