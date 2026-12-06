from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import delete, insert, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError

from book_my_flight.api.deps import DbSession
from book_my_flight.api.v1.schemas import AirlineCreate, AirlineRead, AirlineUpdate
from book_my_flight.core.security import AdminUser
from book_my_flight.db.tables import airlines

router = APIRouter(prefix="/airlines", tags=["airlines"])


async def _get_airline(db: DbSession, airline_id: int) -> RowMapping:
    row = (
        await db.execute(select(airlines).where(airlines.c.id == airline_id))
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Airline not found")
    return row


@router.get("", response_model=list[AirlineRead])
async def list_airlines(
    db: DbSession,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[AirlineRead]:
    """List or search airlines by code or name."""
    stmt = (
        select(airlines)
        .order_by(airlines.c.iata_code)
        .limit(limit)
        .offset(offset)
    )
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                airlines.c.iata_code.ilike(pattern),
                airlines.c.name.ilike(pattern),
            )
        )
    rows = (await db.execute(stmt)).mappings().all()
    return [AirlineRead.model_validate(dict(row)) for row in rows]


@router.get("/{airline_id}", response_model=AirlineRead)
async def get_airline(airline_id: int, db: DbSession) -> AirlineRead:
    return AirlineRead.model_validate(dict(await _get_airline(db, airline_id)))


@router.post("", response_model=AirlineRead, status_code=status.HTTP_201_CREATED)
async def create_airline(
    payload: AirlineCreate, db: DbSession, _admin: AdminUser
) -> AirlineRead:
    """Create an airline (admin only)."""
    try:
        result = await db.execute(
            insert(airlines).values(**payload.model_dump()).returning(*airlines.c)
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Airline code already exists",
        ) from exc
    return AirlineRead.model_validate(dict(result.mappings().one()))


@router.patch("/{airline_id}", response_model=AirlineRead)
async def update_airline(
    airline_id: int, payload: AirlineUpdate, db: DbSession, _admin: AdminUser
) -> AirlineRead:
    """Update an airline (admin only)."""
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=400, detail="No fields to update")

    await _get_airline(db, airline_id)
    try:
        result = await db.execute(
            update(airlines)
            .where(airlines.c.id == airline_id)
            .values(**values)
            .returning(*airlines.c)
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Airline code already exists",
        ) from exc
    return AirlineRead.model_validate(dict(result.mappings().one()))


@router.delete("/{airline_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_airline(
    airline_id: int, db: DbSession, _admin: AdminUser
) -> Response:
    """Delete an airline (admin only). Fails if flights reference it."""
    try:
        result = await db.execute(delete(airlines).where(airlines.c.id == airline_id))
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Airline is referenced by existing flights",
        ) from exc

    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Airline not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
