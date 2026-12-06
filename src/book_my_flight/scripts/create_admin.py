"""Create or promote an admin user.

Usage:
    uv run python -m book_my_flight.scripts.create_admin EMAIL PASSWORD
"""

import argparse
import asyncio

from sqlalchemy import insert, select, update

from book_my_flight.core.security import hash_password
from book_my_flight.db.session import SessionLocal, engine
from book_my_flight.db.tables import users


async def create_admin(email: str, password: str) -> None:
    email = email.strip().lower()
    async with SessionLocal() as db:
        user_id = await db.scalar(select(users.c.id).where(users.c.email == email))
        if user_id is None:
            await db.execute(
                insert(users).values(
                    email=email,
                    hashed_password=hash_password(password),
                    role="admin",
                    is_active=True,
                )
            )
            action = "created"
        else:
            await db.execute(
                update(users)
                .where(users.c.id == user_id)
                .values(
                    hashed_password=hash_password(password),
                    role="admin",
                    is_active=True,
                )
            )
            action = "updated"
        await db.commit()
    await engine.dispose()
    print(f"Admin user {email} {action}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or promote an admin user")
    parser.add_argument("email")
    parser.add_argument("password")
    args = parser.parse_args()
    asyncio.run(create_admin(args.email, args.password))


if __name__ == "__main__":
    main()
