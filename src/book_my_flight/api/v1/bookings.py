from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from book_my_flight.api.deps import DbSession
from book_my_flight.api.v1.schemas import BookingCreate, BookingRead, PaymentRequest
from book_my_flight.core.security import CurrentUser
from book_my_flight.db.tables import (
    booking_passengers,
    bookings,
    flights,
    payments,
    seats,
)
from book_my_flight.services.bookings import (
    HOLD_DURATION,
    available_seat_clause,
    expire_stale_bookings,
    generate_unique_pnr,
    get_booking_detail,
)

router = APIRouter(prefix="/bookings", tags=["bookings"])


def _can_manage(user, booking) -> bool:
    return booking["user_id"] == user["id"] or user["role"] == "admin"


async def _get_owned_booking(
    db: DbSession, booking_id: int, user, *, for_update: bool = False
):
    stmt = select(bookings).where(bookings.c.id == booking_id)
    if for_update:
        stmt = stmt.with_for_update()
    booking = (await db.execute(stmt)).mappings().first()
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    if not _can_manage(user, booking):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this booking",
        )
    return booking


@router.post("", response_model=BookingRead, status_code=status.HTTP_201_CREATED)
async def create_booking(
    payload: BookingCreate, db: DbSession, current_user: CurrentUser
) -> BookingRead:
    """Hold the requested seats and create a booking awaiting payment."""
    now = datetime.now(UTC)
    await expire_stale_bookings(db)

    flight = (
        await db.execute(select(flights).where(flights.c.id == payload.flight_id))
    ).mappings().first()
    if flight is None:
        raise HTTPException(status_code=404, detail="Flight not found")
    if flight["status"] != "scheduled":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Flight is not open for booking",
        )
    if flight["departure_time"] <= now:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Flight has already departed",
        )

    seat_ids = [passenger.seat_id for passenger in payload.passengers]
    # Lock the seat rows in a deterministic order so concurrent bookings either
    # wait or fail here instead of both succeeding.
    seat_rows = (
        await db.execute(
            select(seats)
            .where(
                seats.c.id.in_(seat_ids),
                seats.c.flight_id == payload.flight_id,
                available_seat_clause(now),
            )
            .order_by(seats.c.id)
            .with_for_update()
        )
    ).mappings().all()

    if len(seat_rows) != len(seat_ids):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="One or more selected seats are unavailable",
        )

    # Seats selected above may still be attached to a hold that just expired.
    stale_booking_ids = {
        seat["booking_id"]
        for seat in seat_rows
        if seat["status"] == "held" and seat["booking_id"] is not None
    }
    if stale_booking_ids:
        await db.execute(
            update(seats)
            .where(
                seats.c.booking_id.in_(stale_booking_ids),
                seats.c.status == "held",
            )
            .values(status="available", held_until=None, booking_id=None)
        )
        await db.execute(
            update(bookings)
            .where(bookings.c.id.in_(stale_booking_ids))
            .values(status="expired")
        )

    total_amount = sum((seat["price"] for seat in seat_rows), Decimal("0.00"))
    seat_prices = {seat["id"]: seat["price"] for seat in seat_rows}
    expires_at = now + HOLD_DURATION
    pnr = await generate_unique_pnr(db)

    try:
        booking_id = (
            await db.execute(
                insert(bookings)
                .values(
                    pnr=pnr,
                    user_id=current_user["id"],
                    flight_id=payload.flight_id,
                    status="pending_payment",
                    total_amount=total_amount,
                    currency="USD",
                    expires_at=expires_at,
                )
                .returning(bookings.c.id)
            )
        ).scalar_one()

        await db.execute(
            insert(booking_passengers),
            [
                {
                    "booking_id": booking_id,
                    "seat_id": passenger.seat_id,
                    "price": seat_prices[passenger.seat_id],
                    "full_name": passenger.full_name.strip(),
                    "date_of_birth": passenger.date_of_birth,
                    "passport_number": passenger.passport_number,
                }
                for passenger in payload.passengers
            ],
        )

        await db.execute(
            update(seats)
            .where(seats.c.id.in_(seat_ids))
            .values(
                status="held",
                held_until=expires_at,
                booking_id=booking_id,
            )
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="One or more selected seats are unavailable",
        ) from exc

    detail = await get_booking_detail(db, booking_id)
    assert detail is not None
    return detail


@router.get("", response_model=list[BookingRead])
async def list_my_bookings(
    db: DbSession,
    current_user: CurrentUser,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[BookingRead]:
    """List the current user's bookings, newest first."""
    await expire_stale_bookings(db)
    await db.commit()

    booking_ids = (
        (
            await db.execute(
                select(bookings.c.id)
                .where(bookings.c.user_id == current_user["id"])
                .order_by(bookings.c.created_at.desc(), bookings.c.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )

    details = []
    for booking_id in booking_ids:
        detail = await get_booking_detail(db, booking_id)
        if detail is not None:
            details.append(detail)
    return details


@router.get("/{booking_id}", response_model=BookingRead)
async def get_booking(
    booking_id: int, db: DbSession, current_user: CurrentUser
) -> BookingRead:
    """Get a booking by id (owner or admin)."""
    await expire_stale_bookings(db)
    await db.commit()

    await _get_owned_booking(db, booking_id, current_user)
    detail = await get_booking_detail(db, booking_id)
    assert detail is not None
    return detail


@router.post("/{booking_id}/pay", response_model=BookingRead)
async def pay_booking(
    booking_id: int,
    db: DbSession,
    current_user: CurrentUser,
    payload: PaymentRequest | None = None,
) -> BookingRead:
    """Confirm a pending booking with a mock payment."""
    now = datetime.now(UTC)
    await expire_stale_bookings(db)

    booking = await _get_owned_booking(
        db, booking_id, current_user, for_update=True
    )

    if booking["status"] == "expired":
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Booking hold has expired",
        )
    if booking["status"] != "pending_payment":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Booking is {booking['status']} and cannot be paid",
        )
    if booking["expires_at"] < now:
        await db.execute(
            update(seats)
            .where(seats.c.booking_id == booking_id, seats.c.status == "held")
            .values(status="available", held_until=None, booking_id=None)
        )
        await db.execute(
            update(bookings)
            .where(bookings.c.id == booking_id)
            .values(status="expired")
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Booking hold has expired",
        )

    provider = payload.provider if payload is not None else "mock"
    await db.execute(
        insert(payments).values(
            booking_id=booking_id,
            amount=booking["total_amount"],
            currency=booking["currency"],
            provider=provider,
            status="succeeded",
            transaction_ref=f"mock-{uuid4().hex}",
            paid_at=now,
        )
    )
    await db.execute(
        update(bookings)
        .where(bookings.c.id == booking_id)
        .values(status="confirmed")
    )
    await db.execute(
        update(seats)
        .where(seats.c.booking_id == booking_id, seats.c.status == "held")
        .values(status="booked", held_until=None)
    )
    await db.commit()

    detail = await get_booking_detail(db, booking_id)
    assert detail is not None
    return detail


@router.post("/{booking_id}/cancel", response_model=BookingRead)
async def cancel_booking(
    booking_id: int, db: DbSession, current_user: CurrentUser
) -> BookingRead:
    """Cancel a booking and release its seats (owner or admin)."""
    await expire_stale_bookings(db)

    booking = await _get_owned_booking(
        db, booking_id, current_user, for_update=True
    )

    if booking["status"] in ("cancelled", "expired"):
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Booking is already {booking['status']}",
        )

    if booking["status"] == "confirmed":
        await db.execute(
            update(payments)
            .where(
                payments.c.booking_id == booking_id,
                payments.c.status == "succeeded",
            )
            .values(status="refunded")
        )

    await db.execute(
        update(seats)
        .where(
            seats.c.booking_id == booking_id,
            seats.c.status.in_(("held", "booked")),
        )
        .values(status="available", held_until=None, booking_id=None)
    )
    await db.execute(
        update(bookings)
        .where(bookings.c.id == booking_id)
        .values(status="cancelled")
    )
    await db.commit()

    detail = await get_booking_detail(db, booking_id)
    assert detail is not None
    return detail
