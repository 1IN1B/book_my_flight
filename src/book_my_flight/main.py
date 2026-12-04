from fastapi import FastAPI
app = FastAPI()

@app.get('/')
def read_root():
    return {"message": "Welcome to the Flight Booking API!"}

@app.get("/items/{item_id}")
def read_item(item_id: int, sku: str | None = None):
    return {"item_id": item_id, "sku": sku}
