import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select, update

from book_my_flight.db.tables import bookings, seats


def _payload(flight_id: int, seat_id: int, name: str = "Ada Lovelace") -> dict:
    return {
        "flight_id": flight_id,
        "passengers": [
            {
                "full_name": name,
                "date_of_birth": "1990-01-01",
                "passport_number": "P123456",
                "seat_id": seat_id,
            }
        ],
    }


async def test_booking_payment_and_cancellation(client, create_flight, register_user):
    data = await create_flight(rows=2, seats_per_row=2, base_price="150.00")
    headers = await register_user("booker@example.com")
    flight_id = data["flight"]["id"]
    seat = data["seats"][0]

    response = await client.post(
        "/api/v1/bookings", headers=headers, json=_payload(flight_id, seat["id"])
    )
    assert response.status_code == 201, response.text
    booking = response.json()
    assert booking["status"] == "pending_payment"
    assert len(booking["pnr"]) == 6
    assert Decimal(booking["total_amount"]) == Decimal(seat["price"])
    assert booking["passengers"][0]["seat_id"] == seat["id"]
    assert booking["payments"] == []

    seats_response = await client.get(f"/api/v1/flights/{flight_id}/seats")
    seat_state = next(
        item for item in seats_response.json() if item["id"] == seat["id"]
    )
    assert seat_state["status"] == "held"

    available = await client.get(
        f"/api/v1/flights/{flight_id}/seats", params={"available_only": True}
    )
    assert seat["id"] not in {item["id"] for item in available.json()}

    response = await client.post(
        f"/api/v1/bookings/{booking['id']}/pay",
        headers=headers,
        json={"provider": "mock"},
    )
    assert response.status_code == 200, response.text
    paid = response.json()
    assert paid["status"] == "confirmed"
    assert paid["payments"][0]["status"] == "succeeded"

    seats_response = await client.get(f"/api/v1/flights/{flight_id}/seats")
    seat_state = next(
        item for item in seats_response.json() if item["id"] == seat["id"]
    )
    assert seat_state["status"] == "booked"

    response = await client.post(
        f"/api/v1/bookings/{booking['id']}/cancel", headers=headers
    )
    assert response.status_code == 200, response.text
    cancelled = response.json()
    assert cancelled["status"] == "cancelled"
    assert cancelled["payments"][0]["status"] == "refunded"

    seats_response = await client.get(f"/api/v1/flights/{flight_id}/seats")
    seat_state = next(
        item for item in seats_response.json() if item["id"] == seat["id"]
    )
    assert seat_state["status"] == "available"


async def test_double_booking_same_seat_is_rejected(
    client, create_flight, register_user, db_session
):
    data = await create_flight(rows=1, seats_per_row=1)
    flight_id = data["flight"]["id"]
    seat = data["seats"][0]

    first = await register_user("first@example.com")
    second = await register_user("second@example.com")

    async def attempt(headers, name):
        return await client.post(
            "/api/v1/bookings",
            headers=headers,
            json=_payload(flight_id, seat["id"], name),
        )

    responses = await asyncio.gather(
        attempt(first, "First Passenger"),
        attempt(second, "Second Passenger"),
    )
    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201, 409], [response.text for response in responses]

    count = await db_session.scalar(select(func.count()).select_from(bookings))
    seat_row = (
        await db_session.execute(select(seats).where(seats.c.id == seat["id"]))
    ).mappings().one()

    assert count == 1
    assert seat_row["status"] == "held"


async def test_expired_hold_cannot_be_paid(client, create_flight, register_user, db_session):
    data = await create_flight(rows=1, seats_per_row=1)
    headers = await register_user("late@example.com")
    flight_id = data["flight"]["id"]
    seat = data["seats"][0]

    response = await client.post(
        "/api/v1/bookings", headers=headers, json=_payload(flight_id, seat["id"])
    )
    assert response.status_code == 201
    booking_id = response.json()["id"]

    past = datetime.now(UTC) - timedelta(minutes=5)
    await db_session.execute(
        update(bookings)
        .where(bookings.c.id == booking_id)
        .values(expires_at=past)
    )
    await db_session.execute(
        update(seats)
        .where(seats.c.booking_id == booking_id)
        .values(held_until=past)
    )
    await db_session.commit()

    response = await client.post(
        f"/api/v1/bookings/{booking_id}/pay", headers=headers
    )
    assert response.status_code == 410

    response = await client.get(f"/api/v1/bookings/{booking_id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "expired"

    seats_response = await client.get(f"/api/v1/flights/{flight_id}/seats")
    seat_state = next(
        item for item in seats_response.json() if item["id"] == seat["id"]
    )
    assert seat_state["status"] == "available"


async def test_booking_is_only_visible_to_owner(
    client, create_flight, register_user
):
    data = await create_flight(rows=1, seats_per_row=2)
    owner = await register_user("owner@example.com")
    stranger = await register_user("stranger@example.com")
    seat = data["seats"][0]

    response = await client.post(
        "/api/v1/bookings",
        headers=owner,
        json=_payload(data["flight"]["id"], seat["id"]),
    )
    assert response.status_code == 201
    booking_id = response.json()["id"]

    assert (
        await client.get(f"/api/v1/bookings/{booking_id}", headers=stranger)
    ).status_code == 403
    assert (
        await client.post(f"/api/v1/bookings/{booking_id}/pay", headers=stranger)
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/bookings/{booking_id}/cancel", headers=stranger
        )
    ).status_code == 403


async def test_flight_with_booking_cannot_be_deleted(client, create_flight, register_user):
    data = await create_flight(rows=1, seats_per_row=1)
    headers = await register_user("booker@example.com")
    seat = data["seats"][0]

    response = await client.post(
        "/api/v1/bookings",
        headers=headers,
        json=_payload(data["flight"]["id"], seat["id"]),
    )
    assert response.status_code == 201

    response = await client.delete(
        f"/api/v1/flights/{data['flight']['id']}",
        headers=data["admin_headers"],
    )
    assert response.status_code == 409


async def test_booking_with_seat_from_another_flight_is_rejected(
    client, create_flight, register_user
):
    first = await create_flight(rows=1, seats_per_row=1)
    second = await create_flight(rows=1, seats_per_row=1)
    headers = await register_user("booker@example.com")

    response = await client.post(
        "/api/v1/bookings",
        headers=headers,
        json=_payload(
            first["flight"]["id"], second["seats"][0]["id"]
        ),
    )
    assert response.status_code == 409
