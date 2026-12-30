from uuid import uuid4

from sqlalchemy import text

from src.database.demo_data import install_demo
from src.database.insert_perm import insert_rbac_data
from src.database.team_config import seed_team_config
from tests.api.workflow_helpers import ok


async def test_real_demo_4000(ac, admin_auth, database):
    _, engine = database
    async with engine.begin() as conn:
        admin_id = await conn.scalar(text("select id from users where email='admin@test.com'"))
        await insert_rbac_data(conn)
        await install_demo(conn, admin_id, uuid4().hex)
        await seed_team_config(conn)
        teams = (await conn.scalars(text("select id from teams order by id"))).all()
        assert len(teams) == 4
        assert await conn.scalar(text("select count(*) from tasks")) == 4000
    headers = admin_auth["headers"]
    for team in teams:
        url = f"/api/v1/teams/{team}/tasks"
        flat = ok(await ac.get(url, headers=headers, params={"view": "flat"}))
        columns = ok(await ac.get(url, headers=headers))["columns"]
        assert sum(c["total_count"] for c in columns) == 1000
        assert all(len(c["items"]) == 10 for c in columns)
        assert flat == [task for c in columns for task in c["items"]]
        for c in columns:
            assert c["items"] == sorted(c["items"], key=lambda t: (t["change_stage_at"], t["id"]), reverse=True)
        links = ok(await ac.get(f"/api/v1/teams/{team}/stage/transitions", headers=headers))
        assert len(links["transitions"]) == 2 * len(columns)
