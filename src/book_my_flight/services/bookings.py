import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from book_my_flight.api.v1.schemas import (
    BookingFlightRead,
    BookingPassengerRead,
    BookingRead,
    PaymentRead,
)
from book_my_flight.db.tables import (
    airports,
    booking_passengers,
    bookings,
    flights,
    payments,
    seats,
)

HOLD_DURATION = timedelta(minutes=15)
PNR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PNR_LENGTH = 6


def available_seat_clause(now: datetime) -> ColumnElement[bool]:
    """Seats that are free or whose previous hold has expired."""
    return or_(
        seats.c.status == "available",
        and_(seats.c.status == "held", seats.c.held_until < now),
    )


def generate_pnr() -> str:
    return "".join(secrets.choice(PNR_ALPHABET) for _ in range(PNR_LENGTH))


async def generate_unique_pnr(db: AsyncSession) -> str:
    for _ in range(10):
        pnr = generate_pnr()
        existing = await db.scalar(select(bookings.c.id).where(bookings.c.pnr == pnr))
        if existing is None:
            return pnr
    raise RuntimeError("Could not allocate a unique PNR")


async def expire_stale_bookings(db: AsyncSession) -> int:
    """Mark pending bookings past their hold as expired and release their seats."""
    now = datetime.now(UTC)
    booking_ids = (
        (
            await db.execute(
                select(bookings.c.id).where(
                    bookings.c.status == "pending_payment",
                    bookings.c.expires_at < now,
                )
            )
        )
        .scalars()
        .all()
    )
    if not booking_ids:
        return 0

    await db.execute(
        update(seats)
        .where(
            seats.c.booking_id.in_(booking_ids),
            seats.c.status == "held",
        )
        .values(status="available", held_until=None, booking_id=None)
    )
    await db.execute(
        update(bookings)
        .where(bookings.c.id.in_(booking_ids))
        .values(status="expired")
    )
    return len(booking_ids)


async def get_booking_detail(
    db: AsyncSession, booking_id: int
) -> BookingRead | None:
    row = (
        await db.execute(select(bookings).where(bookings.c.id == booking_id))
    ).mappings().first()
    if row is None:
        return None

    origin = airports.alias("origin_airport")
    destination = airports.alias("destination_airport")
    flight_row = (
        await db.execute(
            select(
                flights.c.id,
                flights.c.flight_number,
                origin.c.iata_code.label("origin"),
                destination.c.iata_code.label("destination"),
                flights.c.departure_time,
                flights.c.arrival_time,
            )
            .select_from(
                flights.join(
                    origin, flights.c.origin_airport_id == origin.c.id
                ).join(
                    destination, flights.c.destination_airport_id == destination.c.id
                )
            )
            .where(flights.c.id == row["flight_id"])
        )
    ).mappings().one()

    passenger_rows = (
        await db.execute(
            select(
                booking_passengers.c.id,
                booking_passengers.c.full_name,
                booking_passengers.c.date_of_birth,
                booking_passengers.c.passport_number,
                booking_passengers.c.seat_id,
                seats.c.seat_number,
                seats.c.cabin_class,
                booking_passengers.c.price,
            )
            .select_from(
                booking_passengers.join(
                    seats, booking_passengers.c.seat_id == seats.c.id
                )
            )
            .where(booking_passengers.c.booking_id == booking_id)
            .order_by(booking_passengers.c.id)
        )
    ).mappings().all()

    payment_rows = (
        await db.execute(
            select(payments)
            .where(payments.c.booking_id == booking_id)
            .order_by(payments.c.id)
        )
    ).mappings().all()

    data = dict(row)
    data["flight"] = BookingFlightRead.model_validate(dict(flight_row))
    data["passengers"] = [
        BookingPassengerRead.model_validate(dict(passenger))
        for passenger in passenger_rows
    ]
    data["payments"] = [
        PaymentRead.model_validate(dict(payment)) for payment in payment_rows
    ]
    return BookingRead.model_validate(data)
