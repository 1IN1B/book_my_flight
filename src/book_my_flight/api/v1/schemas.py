from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

FlightStatus = Literal["scheduled", "departed", "cancelled"]
CabinClass = Literal["economy", "business", "first"]
SeatStatus = Literal["available", "held", "booked"]
BookingStatus = Literal["pending_payment", "confirmed", "cancelled", "expired"]
PaymentStatus = Literal["pending", "succeeded", "failed", "refunded"]


def _normalize_iata(value: str, *, lengths: tuple[int, ...]) -> str:
    value = value.strip().upper()
    if len(value) not in lengths or not value.isalpha():
        allowed = " or ".join(str(length) for length in lengths)
        raise ValueError(f"Code must be {allowed} letters")
    return value


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


# ---------------------------------------------------------------------------
# Airports
# ---------------------------------------------------------------------------


class AirportCreate(BaseModel):
    iata_code: str
    name: str = Field(min_length=1, max_length=255)
    city: str = Field(min_length=1, max_length=100)
    country: str = Field(min_length=1, max_length=100)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)

    @field_validator("iata_code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return _normalize_iata(value, lengths=(3,))


class AirportUpdate(BaseModel):
    iata_code: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    country: str | None = Field(default=None, min_length=1, max_length=100)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("iata_code")
    @classmethod
    def normalize_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_iata(value, lengths=(3,))


class AirportRead(BaseModel):
    id: int
    iata_code: str
    name: str
    city: str
    country: str
    timezone: str


# ---------------------------------------------------------------------------
# Airlines
# ---------------------------------------------------------------------------


class AirlineCreate(BaseModel):
    iata_code: str
    name: str = Field(min_length=1, max_length=255)

    @field_validator("iata_code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return _normalize_iata(value, lengths=(2, 3))


class AirlineUpdate(BaseModel):
    iata_code: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("iata_code")
    @classmethod
    def normalize_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_iata(value, lengths=(2, 3))


class AirlineRead(BaseModel):
    id: int
    iata_code: str
    name: str


# ---------------------------------------------------------------------------
# Flights and seats
# ---------------------------------------------------------------------------


class FlightCreate(BaseModel):
    flight_number: str = Field(min_length=1, max_length=10)
    airline_id: int
    origin_airport_id: int
    destination_airport_id: int
    departure_time: datetime
    arrival_time: datetime
    base_price: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    rows: int = Field(default=6, ge=1, le=26)
    seats_per_row: int = Field(default=6, ge=1, le=10)
    cabin_class: CabinClass = "economy"

    @field_validator("flight_number")
    @classmethod
    def normalize_flight_number(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("departure_time", "arrival_time")
    @classmethod
    def normalize_times(cls, value: datetime) -> datetime:
        return _ensure_utc(value)

    @model_validator(mode="after")
    def validate_flight(self) -> "FlightCreate":
        if self.arrival_time <= self.departure_time:
            raise ValueError("arrival_time must be after departure_time")
        if self.origin_airport_id == self.destination_airport_id:
            raise ValueError("origin and destination airports must differ")
        return self


class FlightUpdate(BaseModel):
    flight_number: str | None = Field(default=None, min_length=1, max_length=10)
    airline_id: int | None = None
    origin_airport_id: int | None = None
    destination_airport_id: int | None = None
    departure_time: datetime | None = None
    arrival_time: datetime | None = None
    base_price: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=2
    )
    status: FlightStatus | None = None

    @field_validator("flight_number")
    @classmethod
    def normalize_flight_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip().upper()

    @field_validator("departure_time", "arrival_time")
    @classmethod
    def normalize_times(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return _ensure_utc(value)


class FlightRead(BaseModel):
    id: int
    flight_number: str
    airline_id: int
    airline_name: str
    origin_airport_id: int
    origin: str
    origin_city: str
    destination_airport_id: int
    destination: str
    destination_city: str
    departure_time: datetime
    arrival_time: datetime
    base_price: Decimal
    status: FlightStatus
    available_seats: int
    min_price: Decimal


class SeatRead(BaseModel):
    id: int
    flight_id: int
    seat_number: str
    cabin_class: CabinClass
    price: Decimal
    status: SeatStatus


# ---------------------------------------------------------------------------
# Bookings and payments
# ---------------------------------------------------------------------------


class PassengerCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=255)
    date_of_birth: date
    passport_number: str | None = Field(default=None, max_length=32)
    seat_id: int

    @field_validator("date_of_birth")
    @classmethod
    def must_be_in_past(cls, value: date) -> date:
        if value >= date.today():
            raise ValueError("date_of_birth must be in the past")
        return value


class BookingCreate(BaseModel):
    flight_id: int
    passengers: list[PassengerCreate] = Field(min_length=1, max_length=9)

    @model_validator(mode="after")
    def no_duplicate_seats(self) -> "BookingCreate":
        seat_ids = [passenger.seat_id for passenger in self.passengers]
        if len(seat_ids) != len(set(seat_ids)):
            raise ValueError("Each passenger must have a distinct seat")
        return self


class PaymentRequest(BaseModel):
    provider: Literal["mock"] = "mock"


class BookingPassengerRead(BaseModel):
    id: int
    full_name: str
    date_of_birth: date
    passport_number: str | None
    seat_id: int
    seat_number: str
    cabin_class: CabinClass
    price: Decimal


class PaymentRead(BaseModel):
    id: int
    booking_id: int
    amount: Decimal
    currency: str
    provider: str
    status: PaymentStatus
    transaction_ref: str
    created_at: datetime
    paid_at: datetime | None


class BookingFlightRead(BaseModel):
    id: int
    flight_number: str
    origin: str
    destination: str
    departure_time: datetime
    arrival_time: datetime


class BookingRead(BaseModel):
    id: int
    pnr: str
    user_id: int
    flight_id: int
    status: BookingStatus
    total_amount: Decimal
    currency: str
    expires_at: datetime
    created_at: datetime
    updated_at: datetime
    flight: BookingFlightRead
    passengers: list[BookingPassengerRead]
    payments: list[PaymentRead]
