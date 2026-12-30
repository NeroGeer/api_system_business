import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_admin_panel_allows_admin(admin_client: AsyncClient):
    response = await admin_client.get("/api/v1/admin")
    assert response.status_code == 200, response.text
    assert response.json()["email"] == "admin@test.com"


@pytest.mark.asyncio
async def test_admin_panel_denies_regular_user(user_client: AsyncClient):
    response = await user_client.get("/api/v1/admin")
    assert response.status_code == 403, response.text
