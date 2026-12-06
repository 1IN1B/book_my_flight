async def test_register_login_and_me(client):
    email = "user@example.com"
    password = "supersecret"

    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == email
    assert body["role"] == "customer"
    assert body["is_active"] is True
    assert "hashed_password" not in body

    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    token = response.json()["access_token"]

    response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.json()["email"] == email


async def test_duplicate_registration_is_rejected(client):
    payload = {"email": "duplicate@example.com", "password": "supersecret"}
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201
    response = await client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 409


async def test_login_rejects_bad_password(client):
    await client.post(
        "/api/v1/auth/register",
        json={"email": "user@example.com", "password": "supersecret"},
    )
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": "wrong-password"},
    )
    assert response.status_code == 401


async def test_me_requires_a_token(client):
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401


async def test_non_admin_cannot_create_airport(client, register_user):
    headers = await register_user("customer@example.com")
    response = await client.post(
        "/api/v1/airports",
        headers=headers,
        json={
            "iata_code": "JFK",
            "name": "John F. Kennedy International",
            "city": "New York",
            "country": "USA",
            "timezone": "America/New_York",
        },
    )
    assert response.status_code == 403
