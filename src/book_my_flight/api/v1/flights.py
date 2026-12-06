from datetime import UTC, date, datetime, time, timedelta
from string import ascii_uppercase

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError

from book_my_flight.api.deps import DbSession
from book_my_flight.api.v1.schemas import (
    FlightCreate,
    FlightRead,
    FlightUpdate,
    SeatRead,
)
from book_my_flight.core.security import AdminUser
from book_my_flight.db.tables import airlines, airports, bookings, flights, seats
from book_my_flight.services.bookings import (
    available_seat_clause,
    expire_stale_bookings,
)

router = APIRouter(prefix="/flights", tags=["flights"])

origin_airport = airports.alias("origin_airport")
destination_airport = airports.alias("destination_airport")


def _flight_select(now: datetime):
    seat_stats = (
        select(
            seats.c.flight_id.label("flight_id"),
            func.count(seats.c.id).label("available_seats"),
            func.min(seats.c.price).label("min_price"),
        )
        .where(available_seat_clause(now))
        .group_by(seats.c.flight_id)
        .subquery()
    )
    return (
        select(
            flights.c.id,
            flights.c.flight_number,
            flights.c.airline_id,
            airlines.c.name.label("airline_name"),
            flights.c.origin_airport_id,
            origin_airport.c.iata_code.label("origin"),
            origin_airport.c.city.label("origin_city"),
            flights.c.destination_airport_id,
            destination_airport.c.iata_code.label("destination"),
            destination_airport.c.city.label("destination_city"),
            flights.c.departure_time,
            flights.c.arrival_time,
            flights.c.base_price,
            flights.c.status,
            func.coalesce(seat_stats.c.available_seats, 0).label("available_seats"),
            func.coalesce(seat_stats.c.min_price, flights.c.base_price).label(
                "min_price"
            ),
        )
        .select_from(
            flights.join(airlines, flights.c.airline_id == airlines.c.id)
            .join(
                origin_airport,
                flights.c.origin_airport_id == origin_airport.c.id,
            )
            .join(
                destination_airport,
                flights.c.destination_airport_id == destination_airport.c.id,
            )
            .outerjoin(seat_stats, seat_stats.c.flight_id == flights.c.id)
        )
    )


async def _get_flight_row(
    db: DbSession, flight_id: int, now: datetime
) -> RowMapping:
    row = (
        await db.execute(
            _flight_select(now).where(flights.c.id == flight_id)
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Flight not found")
    return row


async def _ensure_references(
    db: DbSession,
    airline_id: int,
    origin_airport_id: int,
    destination_airport_id: int,
) -> None:
    if await db.scalar(
        select(airlines.c.id).where(airlines.c.id == airline_id)
    ) is None:
        raise HTTPException(status_code=404, detail="Airline not found")

    for airport_id, label in (
        (origin_airport_id, "Origin"),
        (destination_airport_id, "Destination"),
    ):
        if await db.scalar(
            select(airports.c.id).where(airports.c.id == airport_id)
        ) is None:
            raise HTTPException(status_code=404, detail=f"{label} airport not found")


@router.get("", response_model=list[FlightRead])
async def search_flights(
    db: DbSession,
    origin: str | None = Query(default=None, min_length=3, max_length=3),
    destination: str | None = Query(default=None, min_length=3, max_length=3),
    on: date | None = Query(default=None, alias="date"),
    airline: str | None = Query(default=None, min_length=2, max_length=3),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[FlightRead]:
    """Search scheduled flights by route and departure date."""
    await expire_stale_bookings(db)
    await db.commit()

    now = datetime.now(UTC)
    stmt = (
        _flight_select(now)
        .where(flights.c.status == "scheduled")
        .order_by(flights.c.departure_time, flights.c.id)
        .limit(limit)
        .offset(offset)
    )

    if origin:
        stmt = stmt.where(origin_airport.c.iata_code == origin.upper())
    if destination:
        stmt = stmt.where(destination_airport.c.iata_code == destination.upper())
    if airline:
        stmt = stmt.where(airlines.c.iata_code == airline.upper())
    if on is not None:
        start = datetime.combine(on, time.min, tzinfo=UTC)
        stmt = stmt.where(
            flights.c.departure_time >= start,
            flights.c.departure_time < start + timedelta(days=1),
        )
    else:
        stmt = stmt.where(flights.c.departure_time >= now)

    rows = (await db.execute(stmt)).mappings().all()
    return [FlightRead.model_validate(dict(row)) for row in rows]


@router.get("/{flight_id}", response_model=FlightRead)
async def get_flight(flight_id: int, db: DbSession) -> FlightRead:
    await expire_stale_bookings(db)
    await db.commit()
    row = await _get_flight_row(db, flight_id, datetime.now(UTC))
    return FlightRead.model_validate(dict(row))


@router.get("/{flight_id}/seats", response_model=list[SeatRead])
async def list_flight_seats(
    flight_id: int,
    db: DbSession,
    available_only: bool = Query(default=False),
) -> list[SeatRead]:
    """List the seats on a flight, optionally only those currently available."""
    await expire_stale_bookings(db)
    await db.commit()

    if await db.scalar(select(flights.c.id).where(flights.c.id == flight_id)) is None:
        raise HTTPException(status_code=404, detail="Flight not found")

    stmt = (
        select(
            seats.c.id,
            seats.c.flight_id,
            seats.c.seat_number,
            seats.c.cabin_class,
            seats.c.price,
            seats.c.status,
        )
        .where(seats.c.flight_id == flight_id)
        .order_by(seats.c.id)
    )
    if available_only:
        stmt = stmt.where(seats.c.status == "available")

    rows = (await db.execute(stmt)).mappings().all()
    return [SeatRead.model_validate(dict(row)) for row in rows]


@router.post("", response_model=FlightRead, status_code=status.HTTP_201_CREATED)
async def create_flight(
    payload: FlightCreate, db: DbSession, _admin: AdminUser
) -> FlightRead:
    """Create a flight and generate its seats (admin only)."""
    await _ensure_references(
        db,
        payload.airline_id,
        payload.origin_airport_id,
        payload.destination_airport_id,
    )

    try:
        flight_id = (
            await db.execute(
                insert(flights)
                .values(
                    flight_number=payload.flight_number,
                    airline_id=payload.airline_id,
                    origin_airport_id=payload.origin_airport_id,
                    destination_airport_id=payload.destination_airport_id,
                    departure_time=payload.departure_time,
                    arrival_time=payload.arrival_time,
                    base_price=payload.base_price,
                    status="scheduled",
                )
                .returning(flights.c.id)
            )
        ).scalar_one()

        seat_rows = [
            {
                "flight_id": flight_id,
                "seat_number": f"{row}{ascii_uppercase[column]}",
                "cabin_class": payload.cabin_class,
                "price": payload.base_price,
                "status": "available",
            }
            for row in range(1, payload.rows + 1)
            for column in range(payload.seats_per_row)
        ]
        await db.execute(insert(seats), seat_rows)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A flight with this number and departure time already exists",
        ) from exc

    row = await _get_flight_row(db, flight_id, datetime.now(UTC))
    return FlightRead.model_validate(dict(row))


@router.patch("/{flight_id}", response_model=FlightRead)
async def update_flight(
    flight_id: int, payload: FlightUpdate, db: DbSession, _admin: AdminUser
) -> FlightRead:
    """Update a flight (admin only)."""
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=400, detail="No fields to update")

    current = (
        await db.execute(select(flights).where(flights.c.id == flight_id))
    ).mappings().first()
    if current is None:
        raise HTTPException(status_code=404, detail="Flight not found")

    origin_id = values.get("origin_airport_id", current["origin_airport_id"])
    destination_id = values.get(
        "destination_airport_id", current["destination_airport_id"]
    )
    if origin_id == destination_id:
        raise HTTPException(
            status_code=400,
            detail="origin and destination airports must differ",
        )

    departure = values.get("departure_time", current["departure_time"])
    arrival = values.get("arrival_time", current["arrival_time"])
    if arrival <= departure:
        raise HTTPException(
            status_code=400, detail="arrival_time must be after departure_time"
        )

    await _ensure_references(
        db,
        values.get("airline_id", current["airline_id"]),
        origin_id,
        destination_id,
    )

    try:
        await db.execute(
            update(flights).where(flights.c.id == flight_id).values(**values)
        )
        if "base_price" in values:
            await db.execute(
                update(seats)
                .where(
                    seats.c.flight_id == flight_id,
                    seats.c.status == "available",
                )
                .values(price=values["base_price"])
            )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A flight with this number and departure time already exists",
        ) from exc

    row = await _get_flight_row(db, flight_id, datetime.now(UTC))
    return FlightRead.model_validate(dict(row))


@router.delete("/{flight_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_flight(
    flight_id: int, db: DbSession, _admin: AdminUser
) -> Response:
    """Delete a flight (admin only). Fails if it has bookings."""
    if await db.scalar(select(flights.c.id).where(flights.c.id == flight_id)) is None:
        raise HTTPException(status_code=404, detail="Flight not found")

    has_bookings = await db.scalar(
        select(func.count())
        .select_from(bookings)
        .where(bookings.c.flight_id == flight_id)
    )
    if has_bookings:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Flight has bookings and cannot be deleted",
        )

    await db.execute(delete(flights).where(flights.c.id == flight_id))
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
