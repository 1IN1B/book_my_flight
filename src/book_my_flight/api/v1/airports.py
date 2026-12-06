from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import delete, insert, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError

from book_my_flight.api.deps import DbSession
from book_my_flight.api.v1.schemas import AirportCreate, AirportRead, AirportUpdate
from book_my_flight.core.security import AdminUser
from book_my_flight.db.tables import airports

router = APIRouter(prefix="/airports", tags=["airports"])


async def _get_airport(db: DbSession, airport_id: int) -> RowMapping:
    row = (
        await db.execute(select(airports).where(airports.c.id == airport_id))
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Airport not found")
    return row


@router.get("", response_model=list[AirportRead])
async def list_airports(
    db: DbSession,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[AirportRead]:
    """List or search airports by code, name, city, or country."""
    stmt = (
        select(airports)
        .order_by(airports.c.iata_code)
        .limit(limit)
        .offset(offset)
    )
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                airports.c.iata_code.ilike(pattern),
                airports.c.name.ilike(pattern),
                airports.c.city.ilike(pattern),
                airports.c.country.ilike(pattern),
            )
        )
    rows = (await db.execute(stmt)).mappings().all()
    return [AirportRead.model_validate(dict(row)) for row in rows]


@router.get("/{airport_id}", response_model=AirportRead)
async def get_airport(airport_id: int, db: DbSession) -> AirportRead:
    return AirportRead.model_validate(dict(await _get_airport(db, airport_id)))


@router.post("", response_model=AirportRead, status_code=status.HTTP_201_CREATED)
async def create_airport(
    payload: AirportCreate, db: DbSession, _admin: AdminUser
) -> AirportRead:
    """Create an airport (admin only)."""
    try:
        result = await db.execute(
            insert(airports).values(**payload.model_dump()).returning(*airports.c)
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Airport code already exists",
        ) from exc
    return AirportRead.model_validate(dict(result.mappings().one()))


@router.patch("/{airport_id}", response_model=AirportRead)
async def update_airport(
    airport_id: int, payload: AirportUpdate, db: DbSession, _admin: AdminUser
) -> AirportRead:
    """Update an airport (admin only)."""
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=400, detail="No fields to update")

    await _get_airport(db, airport_id)
    try:
        result = await db.execute(
            update(airports)
            .where(airports.c.id == airport_id)
            .values(**values)
            .returning(*airports.c)
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Airport code already exists",
        ) from exc
    return AirportRead.model_validate(dict(result.mappings().one()))


@router.delete("/{airport_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_airport(
    airport_id: int, db: DbSession, _admin: AdminUser
) -> Response:
    """Delete an airport (admin only). Fails if flights reference it."""
    try:
        result = await db.execute(delete(airports).where(airports.c.id == airport_id))
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Airport is referenced by existing flights",
        ) from exc

    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Airport not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
