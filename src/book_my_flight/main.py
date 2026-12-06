from fastapi import FastAPI

from book_my_flight.api.v1 import airlines, airports, auth, bookings, flights

app = FastAPI(title="Book My Flight API", version="0.1.0")

for router in (auth.router, airports.router, airlines.router, flights.router, bookings.router):
    app.include_router(router, prefix="/api/v1")


@app.get("/")
def read_root():
    return {"message": "Welcome to the Flight Booking API!"}


@app.get("/items/{item_id}")
def read_item(item_id: int, sku: str | None = None):
    return {"item_id": item_id, "sku": sku}
