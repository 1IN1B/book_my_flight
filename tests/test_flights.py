from datetime import UTC, datetime, timedelta
from decimal import Decimal


async def test_create_and_search_flight(client, create_flight):
    data = await create_flight(rows=2, seats_per_row=2, base_price="150.00")
    flight = data["flight"]

    assert flight["available_seats"] == 4
    assert Decimal(flight["min_price"]) == Decimal("150.00")
    assert flight["status"] == "scheduled"
    assert len(data["seats"]) == 4
    assert {seat["seat_number"] for seat in data["seats"]} == {
        "1A",
        "1B",
        "2A",
        "2B",
    }

    response = await client.get(
        "/api/v1/flights",
        params={
            "origin": data["origin"]["iata_code"],
            "destination": data["destination"]["iata_code"],
            "date": data["departure"].date().isoformat(),
        },
    )
    assert response.status_code == 200
    results = response.json()
    assert any(item["id"] == flight["id"] for item in results)


async def test_search_by_other_date_returns_nothing(client, create_flight):
    await create_flight()
    far_future = (datetime.now(UTC) + timedelta(days=3650)).date().isoformat()
    response = await client.get("/api/v1/flights", params={"date": far_future})
    assert response.status_code == 200
    assert response.json() == []


async def test_seats_endpoint_can_filter_available(client, create_flight):
    data = await create_flight(rows=1, seats_per_row=2)
    response = await client.get(
        f"/api/v1/flights/{data['flight']['id']}/seats",
        params={"available_only": True},
    )
    assert response.status_code == 200
    assert len(response.json()) == 2


async def test_update_flight_price_updates_available_seats(client, create_flight):
    data = await create_flight(base_price="150.00")
    flight_id = data["flight"]["id"]

    response = await client.patch(
        f"/api/v1/flights/{flight_id}",
        headers=data["admin_headers"],
        json={"base_price": "200.00"},
    )
    assert response.status_code == 200
    assert Decimal(response.json()["base_price"]) == Decimal("200.00")

    seats = await client.get(f"/api/v1/flights/{flight_id}/seats")
    assert all(
        Decimal(seat["price"]) == Decimal("200.00") for seat in seats.json()
    )


async def test_flight_rejects_arrival_before_departure(client, create_flight):
    data = await create_flight()
    departure = datetime.now(UTC) + timedelta(days=2)

    response = await client.post(
        "/api/v1/flights",
        headers=data["admin_headers"],
        json={
            "flight_number": "BAD100",
            "airline_id": data["airline"]["id"],
            "origin_airport_id": data["origin"]["id"],
            "destination_airport_id": data["destination"]["id"],
            "departure_time": departure.isoformat(),
            "arrival_time": (departure - timedelta(hours=1)).isoformat(),
            "base_price": "100.00",
            "rows": 1,
            "seats_per_row": 1,
        },
    )
    assert response.status_code == 422


async def test_unknown_airline_is_rejected(client, create_flight):
    data = await create_flight()
    departure = datetime.now(UTC) + timedelta(days=2)

    response = await client.post(
        "/api/v1/flights",
        headers=data["admin_headers"],
        json={
            "flight_number": "NOPE100",
            "airline_id": 999999,
            "origin_airport_id": data["origin"]["id"],
            "destination_airport_id": data["destination"]["id"],
            "departure_time": departure.isoformat(),
            "arrival_time": (departure + timedelta(hours=2)).isoformat(),
            "base_price": "100.00",
            "rows": 1,
            "seats_per_row": 1,
        },
    )
    assert response.status_code == 404


async def test_delete_flight_without_bookings(client, create_flight):
    data = await create_flight()
    response = await client.delete(
        f"/api/v1/flights/{data['flight']['id']}",
        headers=data["admin_headers"],
    )
    assert response.status_code == 204

    response = await client.get(f"/api/v1/flights/{data['flight']['id']}")
    assert response.status_code == 404
