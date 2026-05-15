#!/usr/bin/env python3
"""Create or promote an admin user.

Usage:
    python -m scripts.create_admin <email> <password> [--name "Display Name"]

If the email already exists, the account is promoted to role=admin and the
password is reset. If not, a fresh admin user is created.
"""

import argparse
import asyncio
import sys

from sqlalchemy import select

import app.models  # noqa: F401  ensure models registered
from app.core.security import hash_password
from app.db.postgres import AsyncSessionLocal, create_all
from app.models import User
from app.services.billing_service import BillingService


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("password")
    parser.add_argument("--name", default=None, help="Display name (optional)")
    args = parser.parse_args()

    await create_all()

    async with AsyncSessionLocal() as db:
        existing = await db.execute(select(User).where(User.email == args.email))
        user = existing.scalar_one_or_none()
        created = False
        if user is None:
            user = User(
                email=args.email,
                password_hash=hash_password(args.password),
                display_name=args.name or args.email.split("@")[0],
                role="admin",
                status="active",
            )
            db.add(user)
            await db.flush()
            await BillingService(db).ensure_account(user)
            created = True
        else:
            user.password_hash = hash_password(args.password)
            user.role = "admin"
            user.status = "active"
            if args.name:
                user.display_name = args.name

        await db.commit()
        await db.refresh(user)

        action = "created" if created else "promoted"
        print(f"admin {action}: {user.email} (id={user.id})")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(130)
