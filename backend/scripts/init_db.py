#!/usr/bin/env python3
"""Initialize or migrate the MVP database schema.

For this MVP we still use SQLAlchemy metadata.create_all(), but isolate it in a script
so production startup can later switch to Alembic without touching app startup.
"""

import asyncio

import app.models  # noqa: F401
from app.db.postgres import create_all


async def main() -> None:
    await create_all()
    print("database schema ensured")


if __name__ == "__main__":
    asyncio.run(main())
