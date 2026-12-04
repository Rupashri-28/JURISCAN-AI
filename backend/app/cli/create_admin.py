"""Create (or reset the password of) the platform ADMIN account.

Usage, from the backend directory:

    python -m app.cli.create_admin            # create ADMIN, prompt for a password
    python -m app.cli.create_admin --reset    # set a new password for ADMIN

The password is read interactively (never from the command line) and must be
at least 12 characters. Resetting revokes every existing ADMIN session. This is
the only way to provision an admin outside development; there is no public
admin registration.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import User
from app.services.admin import ADMIN_EMAIL, ADMIN_USERNAME, find_admin, record_admin_action
from app.services.users import revoke_user_sessions

MIN_LENGTH = 12


def _read_password() -> str:
    first = getpass.getpass("New ADMIN password: ")
    if len(first) < MIN_LENGTH:
        sys.exit(f"Password must be at least {MIN_LENGTH} characters.")
    if first != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reset", action="store_true", help="reset the existing ADMIN password")
    parser.add_argument("--email", default=ADMIN_EMAIL, help="contact email for a new ADMIN")
    args = parser.parse_args(argv)

    with SessionLocal() as db:
        admin = find_admin(db)
        if args.reset:
            if admin is None:
                sys.exit("No ADMIN account exists; run without --reset to create it.")
            admin.hashed_password = hash_password(_read_password())
            admin.must_change_password = False
            admin.is_active = True
            record_admin_action(db, None, "admin.password_reset_cli", target=admin)
            revoke_user_sessions(db, admin)  # commits
            print("ADMIN password reset; existing ADMIN sessions were revoked.")
            return 0

        if admin is not None:
            sys.exit("An ADMIN account already exists; use --reset to change its password.")
        if db.scalar(select(User.id).where(User.email == args.email)) is not None:
            sys.exit(f"{args.email} is already registered; pass a different --email.")
        admin = User(
            email=args.email,
            username=ADMIN_USERNAME,
            full_name="Platform Administrator",
            role="admin",
            hashed_password=hash_password(_read_password()),
            must_change_password=False,
            is_active=True,
        )
        db.add(admin)
        db.flush()
        record_admin_action(db, None, "admin.create_cli", target=admin)
        db.commit()
        print(f"Created ADMIN account (sign in with username {ADMIN_USERNAME}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
