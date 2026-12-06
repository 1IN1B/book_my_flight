# Book My Flight

Book My Flight is a flight booking API built with FastAPI, SQLAlchemy, and PostgreSQL. Customers can create an account, search for flights, choose seats, hold them for 15 minutes, and pay with a mock payment provider. Admins can manage airports, airlines, and flights.

The API comes with automatic OpenAPI documentation and a full test suite.

## 1. Introduction

The project has two user roles.

Customers register, log in, search for scheduled flights, view available seats, create a booking, and pay. A new booking holds its seats for 15 minutes. If the customer does not pay in time, the hold expires and the seats become available again.

Admins manage the inventory. They create airports, airlines, and flights. Seats are generated automatically for each flight. Admin routes require an admin account.

The booking flow protects against double booking. When two customers try to book the same seat at the same time, one request succeeds and the other receives a 409 response.

## 2. Installation

### Requirements

1. uv
2. Docker Desktop or Docker Engine
3. Git

### Steps

1. Clone the repository and enter the folder.

   ```sh
   git clone https://github.com/1IN1B/book_my_flight.git
   cd book_my_flight
   ```

   If you already have the project folder, skip this step.

2. Install the dependencies.

   ```sh
   uv sync
   ```

3. Create the environment file.

   ```sh
   cp .env.example .env
   ```

   Open `.env` and fill in the values described in the table below.

4. Start PostgreSQL.

   ```sh
   docker compose up -d
   docker compose ps
   ```

   Wait until the database container reports that it is healthy.

5. Create the database tables.

   ```sh
   uv run alembic upgrade head
   ```

6. Create an admin account.

   ```sh
   uv run python -m book_my_flight.scripts.create_admin admin@example.com supersecret
   ```

7. Start the API.

   ```sh
   uv run fastapi dev src/book_my_flight/main.py
   ```

8. Open the interactive API docs at http://127.0.0.1:8000/docs.

### Environment variables

| Variable | Meaning |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string used by the API |
| `POSTGRES_PASSWORD` | Password for the database container. Use the same password in `DATABASE_URL` |
| `JWT_SECRET` | Long random string used to sign access tokens |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Optional token lifetime in minutes. The default is 30 |

### Run the tests

```sh
uv run pytest
```

The tests use a separate database named `book_my_flight_test`. This database is created automatically, so your development data is not changed.

## 3. Documentation

### Main features

1. Accounts and login: register and log in with email and password, then use a JWT bearer token on protected routes.
2. Roles: customers manage their own bookings, while admins manage inventory and can access any booking.
3. Inventory: admins create and update airports, airlines, and flights. Seats are generated automatically when a flight is created.
4. Flight search: search by origin, destination, date, and airline. Results include the number of available seats and the lowest price.
5. Booking and seat hold: a booking locks the selected seats, creates a 6 character PNR, and holds the seats for 15 minutes.
6. Mock payment: paying confirms the booking and marks the seats as booked.
7. Cancellation: cancelling releases the seats and marks a successful mock payment as refunded.
8. Expired holds: unpaid bookings expire after 15 minutes, and their seats return to available. Expiry is cleaned up automatically when the API is used.
9. Double booking protection: concurrent requests for the same seat are serialized, so only one request can succeed.
10. Tests: the test suite covers auth, roles, flight management, search, booking, payment, cancellation, expiry, and concurrent double booking.

### Main endpoints

| Action | Route | Who |
| --- | --- | --- |
| Create an account | `POST /api/v1/auth/register` | Public |
| Log in | `POST /api/v1/auth/login` | Public |
| Get the current user | `GET /api/v1/auth/me` | Logged in user |
| Search flights | `GET /api/v1/flights` | Public |
| View flight seats | `GET /api/v1/flights/{id}/seats` | Public |
| Create a booking | `POST /api/v1/bookings` | Customer |
| List my bookings | `GET /api/v1/bookings` | Customer |
| Get a booking | `GET /api/v1/bookings/{id}` | Owner or admin |
| Pay a booking | `POST /api/v1/bookings/{id}/pay` | Owner or admin |
| Cancel a booking | `POST /api/v1/bookings/{id}/cancel` | Owner or admin |
| Manage airports | `/api/v1/airports` | Admin |
| Manage airlines | `/api/v1/airlines` | Admin |
| Manage flights | `/api/v1/flights` | Admin |

### Booking and seat states

A booking starts as `pending_payment`. A successful payment changes it to `confirmed`. Cancelling changes it to `cancelled`. If the hold runs out, it becomes `expired`.

A seat starts as `available`. Creating a booking changes it to `held`. Payment changes it to `booked`. Cancellation or expiry changes it back to `available`.

### API documentation

Swagger UI is available at http://127.0.0.1:8000/docs

The raw OpenAPI schema is available at http://127.0.0.1:8000/openapi.json
