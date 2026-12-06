from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    UniqueConstraint,
    func,
)

metadata = MetaData()

users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True),
    Column("email", String(255), nullable=False, unique=True, index=True),
    Column("hashed_password", String(255), nullable=False),
    Column("role", String(20), nullable=False, default="customer"),
    Column("is_active", Boolean, nullable=False, default=True),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
)

airports = Table(
    "airports", metadata,
    Column("id", Integer, primary_key=True),
    Column("iata_code", String(3), nullable=False, unique=True, index=True),
    Column("name", String(255), nullable=False),
    Column("city", String(100), nullable=False),
    Column("country", String(100), nullable=False),
    Column("timezone", String(64), nullable=False, server_default="UTC"),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    ),
)

airlines = Table(
    "airlines", metadata,
    Column("id", Integer, primary_key=True),
    Column("iata_code", String(3), nullable=False, unique=True, index=True),
    Column("name", String(255), nullable=False),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    ),
)

flights = Table(
    "flights", metadata,
    Column("id", Integer, primary_key=True),
    Column("flight_number", String(10), nullable=False),
    Column(
        "airline_id",
        ForeignKey("airlines.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "origin_airport_id",
        ForeignKey("airports.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "destination_airport_id",
        ForeignKey("airports.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("departure_time", DateTime(timezone=True), nullable=False),
    Column("arrival_time", DateTime(timezone=True), nullable=False),
    Column("base_price", Numeric(10, 2), nullable=False),
    Column("status", String(20), nullable=False, server_default="scheduled"),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    ),
    UniqueConstraint(
        "airline_id",
        "flight_number",
        "departure_time",
        name="uq_flights_airline_number_departure",
    ),
    CheckConstraint(
        "status IN ('scheduled', 'departed', 'cancelled')",
        name="ck_flights_status",
    ),
    CheckConstraint("arrival_time > departure_time", name="ck_flights_times"),
    CheckConstraint("base_price >= 0", name="ck_flights_base_price"),
    Index(
        "ix_flights_route_departure",
        "origin_airport_id",
        "destination_airport_id",
        "departure_time",
    ),
)

bookings = Table(
    "bookings", metadata,
    Column("id", Integer, primary_key=True),
    Column("pnr", String(8), nullable=False, unique=True, index=True),
    Column(
        "user_id",
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "flight_id",
        ForeignKey("flights.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column("status", String(20), nullable=False, server_default="pending_payment"),
    Column("total_amount", Numeric(10, 2), nullable=False),
    Column("currency", String(3), nullable=False, server_default="USD"),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    ),
    Column(
        "updated_at",
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    ),
    CheckConstraint(
        "status IN ('pending_payment', 'confirmed', 'cancelled', 'expired')",
        name="ck_bookings_status",
    ),
    CheckConstraint("total_amount >= 0", name="ck_bookings_total_amount"),
)

seats = Table(
    "seats", metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "flight_id",
        ForeignKey("flights.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("seat_number", String(5), nullable=False),
    Column("cabin_class", String(20), nullable=False, server_default="economy"),
    Column("price", Numeric(10, 2), nullable=False),
    Column("status", String(20), nullable=False, server_default="available"),
    Column("held_until", DateTime(timezone=True), nullable=True),
    Column(
        "booking_id",
        ForeignKey("bookings.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    ),
    UniqueConstraint("flight_id", "seat_number", name="uq_seats_flight_number"),
    CheckConstraint(
        "status IN ('available', 'held', 'booked')", name="ck_seats_status"
    ),
    CheckConstraint(
        "cabin_class IN ('economy', 'business', 'first')",
        name="ck_seats_cabin_class",
    ),
    CheckConstraint("price >= 0", name="ck_seats_price"),
)

booking_passengers = Table(
    "booking_passengers", metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "booking_id",
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column(
        "seat_id",
        ForeignKey("seats.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column("price", Numeric(10, 2), nullable=False),
    Column("full_name", String(255), nullable=False),
    Column("date_of_birth", Date, nullable=False),
    Column("passport_number", String(32), nullable=True),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    ),
    UniqueConstraint("booking_id", "seat_id", name="uq_booking_passengers_seat"),
    CheckConstraint("price >= 0", name="ck_booking_passengers_price"),
)

payments = Table(
    "payments", metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "booking_id",
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("amount", Numeric(10, 2), nullable=False),
    Column("currency", String(3), nullable=False, server_default="USD"),
    Column("provider", String(30), nullable=False, server_default="mock"),
    Column("status", String(20), nullable=False, server_default="pending"),
    Column("transaction_ref", String(64), nullable=False, unique=True),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    ),
    Column("paid_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "status IN ('pending', 'succeeded', 'failed', 'refunded')",
        name="ck_payments_status",
    ),
    CheckConstraint("amount >= 0", name="ck_payments_amount"),
)
