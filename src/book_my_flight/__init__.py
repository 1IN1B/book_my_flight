def main() -> None:
    import uvicorn

    uvicorn.run("book_my_flight.main:app", host="127.0.0.1", port=8000)
