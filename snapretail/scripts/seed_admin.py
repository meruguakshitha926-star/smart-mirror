"""
scripts/seed_admin.py
Creates (or resets the password for) the SnapRetail admin account.
The password is bcrypt-hashed before it ever touches the database —
plaintext is never stored or logged.

Usage (interactive, recommended — password isn't left in shell history):
    python -m scripts.seed_admin --username admin

Usage (non-interactive, e.g. container init scripts):
    ADMIN_BOOTSTRAP_USERNAME=admin ADMIN_BOOTSTRAP_PASSWORD='...' python -m scripts.seed_admin
"""

from __future__ import annotations

import argparse
import getpass
import sys

from auth.security import hash_password
from config import settings
from database.postgres_pool import db_pool
from database import repository


def main() -> int:
    parser = argparse.ArgumentParser(description="Create or reset the SnapRetail admin account")
    parser.add_argument("--username", default=None, help="Admin username (default: env ADMIN_BOOTSTRAP_USERNAME or 'admin')")
    args = parser.parse_args()

    username = args.username or settings.admin_auth.bootstrap_username

    password = settings.admin_auth.bootstrap_password
    if not password:
        password = getpass.getpass(f"Set password for admin user '{username}': ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Passwords did not match.")
            return 1

    if len(password) < 8:
        print("Password must be at least 8 characters.")
        return 1

    if not db_pool.initialize():
        print("Could not connect to PostgreSQL. Check your POSTGRES_* environment variables.")
        return 1

    repository.initialize_schema()
    password_hash = hash_password(password)
    repository.create_admin_user(username, password_hash)
    print(f"Admin account ready: username='{username}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
