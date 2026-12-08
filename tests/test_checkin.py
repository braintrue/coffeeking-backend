"""원래 있던 체크인/테이블 테스트.

경위(2026-12-08): 이 파일의 async 테스트 2건은 원래 2025-12-23 커밋 229bf42에서
`app/routers/checkin.py`, `app/models/checkin.py`와 함께 들어왔습니다. 그런데 그 테스트가
기대하는 `app/models/user.py`, `app/utils/auth.py`는 이 저장소 이력 어디에도 존재한 적이
없고(원 라우터는 import 단계에서 실패), `app/main.py`는 checkin 라우터를 등록하지 않습니다.
게다가 `pytest-asyncio`가 requirements에 없어 async 테스트는 실행되지 않고 조용히 skip되어
한 번도 통과한 적이 없었습니다. pytest-asyncio를 추가하면서 드러난 실패를, 현재 앱이 실제로
제공하는 규약(`/auth/register` 201 + email 로그인, `/tables` 의 `location_code` 필터)을
async로 검증하도록 맞췄습니다. 체크인 기능 자체는 아래 skip 자리표시 테스트로 남겨 둡니다.
"""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


def _unique_email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


async def _register_and_login(client: AsyncClient, email: str, password: str = "test123") -> dict:
    """현재 앱 규약으로 회원가입(201) + 로그인(email) 후 인증 헤더를 돌려준다."""
    register = await client.post(
        "/auth/register",
        json={"email": email, "password": password, "full_name": "12층 테스터"},
    )
    assert register.status_code == 201, register.text

    login = await client.post(
        "/auth/login",
        data={"username": email, "password": password},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.mark.asyncio
async def test_async_table_create_and_list_by_location():
    """async 경로로 테이블 생성 → 조회 전체 플로우 (location_code 기준)."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = await _register_and_login(client, _unique_email("checkin_test"))

        created = await client.post(
            "/tables/",
            json={"name": "12F-1", "capacity": 4, "tagline": "12층 테스트 테이블", "location_code": "company-12f"},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        table = created.json()
        assert table["location_code"] == "company-12f"
        assert table["name"] == "12F-1"

        listing = await client.get("/tables/", params={"location_code": "company-12f"}, headers=headers)
        assert listing.status_code == 200, listing.text
        tables = listing.json()
        assert len(tables) == 1
        assert tables[0]["location_code"] == "company-12f"
        assert tables[0]["id"] == table["id"]


@pytest.mark.asyncio
async def test_async_table_location_isolation():
    """다른 위치(층)의 테이블은 같은 사용자에게도 보이지 않아야 한다."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = await _register_and_login(client, _unique_email("user13f"))

        for name, location in (("12F-A", "company-12f"), ("13F-B", "company-13f")):
            resp = await client.post(
                "/tables/",
                json={"name": name, "capacity": 2, "location_code": location},
                headers=headers,
            )
            assert resp.status_code == 201, resp.text

        only_12f = await client.get("/tables/", params={"location_code": "company-12f"}, headers=headers)
        assert only_12f.status_code == 200, only_12f.text
        names = [t["name"] for t in only_12f.json()]
        assert names == ["12F-A"]

        only_13f = await client.get("/tables/", params={"location_code": "company-13f"}, headers=headers)
        assert only_13f.status_code == 200, only_13f.text
        assert [t["name"] for t in only_13f.json()] == ["13F-B"]


@pytest.mark.skip(
    reason="checkin 라우터·모델 미구현 (app/routers/checkin.py가 없는 모듈을 import, main.py에 미등록) — 백로그"
)
@pytest.mark.asyncio
async def test_checkin_flow_placeholder():
    """체크인 기능이 구현되면 되살릴 시나리오.

    의도: 체크인 전 `/tables` 400("체크인이 필요합니다") → 체크인(location_code)
    → 테이블 생성 시 체크인 위치 자동 적용 → 체크인 위치의 테이블만 조회
    → 체크아웃 후 다시 400. 구현 시 `app/routers/checkin.py`의 import 정리와
    `app/main.py` 등록, `app/models/user.py`·`app/utils/auth.py`(또는 현재 auth 모듈로의 교체)가
    선행되어야 한다.
    """
    pytest.skip("checkin 기능 구현 전까지 실행하지 않는다")
