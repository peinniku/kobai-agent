from __future__ import annotations

from httpx import AsyncClient

from tests.api.conftest import login


async def test_login_and_me(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    r = await client.get("/api/auth/me", headers=h)
    assert r.status_code == 200
    me = r.json()
    assert me["name"] == "水野 遥"
    assert me["role"] == "buyer"
    assert me["department_name"] == "購買課"


async def test_wrong_password(client: AsyncClient) -> None:
    r = await client.post("/api/auth/login", json={"login": "mizuno", "password": "nope"})
    assert r.status_code == 401


async def test_requires_token(client: AsyncClient) -> None:
    assert (await client.get("/api/auth/me")).status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert (await client.get("/api/auth/me", headers=bad)).status_code == 401


async def test_logout_revokes_only_that_session(client: AsyncClient) -> None:
    tab1 = await login(client, "mizuno")
    tab2 = await login(client, "mizuno")
    assert (await client.post("/api/auth/logout", headers=tab1)).status_code == 204
    assert (await client.get("/api/auth/me", headers=tab1)).status_code == 401
    assert (await client.get("/api/auth/me", headers=tab2)).status_code == 200


async def test_two_accounts_side_by_side(client: AsyncClient) -> None:
    buyer = await login(client, "mizuno")
    approver = await login(client, "ishida")
    assert (await client.get("/api/auth/me", headers=buyer)).json()["login"] == "mizuno"
    me = (await client.get("/api/auth/me", headers=approver)).json()
    assert me["login"] == "ishida" and me["tier"] == "T2"


async def test_admin_only(client: AsyncClient) -> None:
    buyer = await login(client, "mizuno")
    assert (await client.get("/api/admin/users", headers=buyer)).status_code == 403
    admin = await login(client, "mori")
    r = await client.get("/api/admin/users", headers=admin)
    assert r.status_code == 200
    assert len(r.json()) == 12


async def test_demo_accounts(client: AsyncClient) -> None:
    r = await client.get("/api/auth/demo-accounts")
    assert r.status_code == 200
    body = r.json()
    assert body["password"] == "test-pass"
    assert {"login", "name", "role", "title"} == set(body["accounts"][0])
