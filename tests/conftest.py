import secrets
from datetime import UTC, datetime, timedelta
from string import ascii_uppercase

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from book_my_flight.core.config import settings
from book_my_flight.core.security import hash_password
from book_my_flight.db.session import engine as app_engine
from book_my_flight.db.session import get_db
from book_my_flight.db.tables import metadata, users
from book_my_flight.main import app

_base_url = make_url(settings.database_url)
TEST_DATABASE = f"{_base_url.database}_test"
test_url = _base_url.set(database=TEST_DATABASE)
admin_url = _base_url.set(database="postgres")

test_engine = create_async_engine(test_url, pool_pre_ping=True)
TestSession = async_sessionmaker(test_engine, expire_on_commit=False)

ALL_TABLES = (
    "users, airports, airlines, flights, bookings, seats, "
    "booking_passengers, payments"
)


async def _override_get_db():
    async with TestSession() as session:
        yield session


@pytest_asyncio.fixture(scope="session", autouse=True)
async def test_database():
    admin_engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    async with admin_engine.connect() as connection:
        exists = await connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": TEST_DATABASE},
        )
        if not exists:
            await connection.execute(text(f'CREATE DATABASE "{TEST_DATABASE}"'))
    await admin_engine.dispose()

    async with test_engine.begin() as connection:
        await connection.run_sync(metadata.drop_all)
        await connection.run_sync(metadata.create_all)

    app.dependency_overrides[get_db] = _override_get_db
    yield
    app.dependency_overrides.pop(get_db, None)

    async with test_engine.begin() as connection:
        await connection.run_sync(metadata.drop_all)
    await test_engine.dispose()
    await app_engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def clean_database(test_database):
    async with test_engine.begin() as connection:
        await connection.execute(
            text(f"TRUNCATE {ALL_TABLES} RESTART IDENTITY CASCADE")
        )
    yield


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


@pytest_asyncio.fixture
async def db_session():
    async with TestSession() as session:
        yield session


@pytest_asyncio.fixture
async def register_user(client):
    async def _register(email: str, password: str = "supersecret"):
        response = await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": password},
        )
        assert response.status_code == 201, response.text
        response = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        assert response.status_code == 200, response.text
        token = response.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    return _register


@pytest_asyncio.fixture
async def admin_headers(client):
    email = "admin@example.com"
    async with TestSession() as session:
        await session.execute(
            insert(users).values(
                email=email,
                hashed_password=hash_password("supersecret"),
                role="admin",
                is_active=True,
            )
        )
        await session.commit()

    response = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "supersecret"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _letters(count: int) -> str:
    return "".join(secrets.choice(ascii_uppercase) for _ in range(count))


@pytest_asyncio.fixture
async def create_flight(client, admin_headers):
    async def _create(
        *,
        rows: int = 2,
        seats_per_row: int = 2,
        base_price: str = "150.00",
        days_ahead: int = 7,
    ):
        origin_code = _letters(3)
        destination_code = _letters(3)
        airline_code = _letters(2)

        origin = await client.post(
            "/api/v1/airports",
            headers=admin_headers,
            json={
                "iata_code": origin_code,
                "name": f"{origin_code} International",
                "city": "Origin City",
                "country": "Testland",
                "timezone": "UTC",
            },
        )
        assert origin.status_code == 201, origin.text

        destination = await client.post(
            "/api/v1/airports",
            headers=admin_headers,
            json={
                "iata_code": destination_code,
                "name": f"{destination_code} International",
                "city": "Destination City",
                "country": "Testland",
                "timezone": "UTC",
            },
        )
        assert destination.status_code == 201, destination.text

        airline = await client.post(
            "/api/v1/airlines",
            headers=admin_headers,
            json={"iata_code": airline_code, "name": f"{airline_code} Airways"},
        )
        assert airline.status_code == 201, airline.text

        departure = (
            datetime.now(UTC) + timedelta(days=days_ahead)
        ).replace(minute=0, second=0, microsecond=0)
        arrival = departure + timedelta(hours=3)
        flight = await client.post(
            "/api/v1/flights",
            headers=admin_headers,
            json={
                "flight_number": f"{airline_code}{secrets.randbelow(9000) + 1000}",
                "airline_id": airline.json()["id"],
                "origin_airport_id": origin.json()["id"],
                "destination_airport_id": destination.json()["id"],
                "departure_time": departure.isoformat(),
                "arrival_time": arrival.isoformat(),
                "base_price": base_price,
                "rows": rows,
                "seats_per_row": seats_per_row,
                "cabin_class": "economy",
            },
        )
        assert flight.status_code == 201, flight.text

        seats = await client.get(f"/api/v1/flights/{flight.json()['id']}/seats")
        assert seats.status_code == 200, seats.text

        return {
            "flight": flight.json(),
            "seats": seats.json(),
            "origin": origin.json(),
            "destination": destination.json(),
            "airline": airline.json(),
            "departure": departure,
            "admin_headers": admin_headers,
        }

    return _create
