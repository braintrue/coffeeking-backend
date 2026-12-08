"""체크인 기능 테스트.

경위: 이 파일의 async 테스트 2건은 2025-12-23 커밋 229bf42에서 `app/routers/checkin.py`,
`app/models/checkin.py`와 함께 들어왔지만, 그 라우터가 없는 모듈(`app.models.user`,
`app.utils.auth`)을 import해 앱에 등록될 수 없었고 pytest-asyncio도 없어 한 번도 실행되지
않았다. 2026-12-08 커밋 b5236d8에서 두 테스트를 현재 앱 규약(/auth/register 201 + email
로그인, /tables 의 location_code 필터)에 맞춰 되살리고 체크인 시나리오는 skip 자리표시로
남겨 두었다. 이번 커밋에서 체크인 기능을 실제 앱 구조(SQLAlchemy + SQLite session, JWT
`get_current_user`)에 맞춰 구현하고, 자리표시 테스트를 아래 실제 테스트로 교체했다.

앱이 의도하는 시나리오:
    체크인 전 status=false -> 체크인(location_code) -> status=true
    -> 다른 위치로 재체크인하면 이전 체크인 비활성화 -> 체크아웃하면 status=false
    (기존 `/tables` 등은 체크인을 요구하지 않으므로 그대로 동작해야 한다.)
"""

import uuid
from datetime import datetime, timedelta

import pytest
from fastapi import status
from httpx import ASGITransport, AsyncClient

import app.database as db_module
from app.main import app
from app.models.checkin import CheckIn

CHECKIN_TTL_HOURS = 4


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


def _db_session():
    """테스트용 in-memory DB 세션 (conftest 가 SessionLocal 을 교체해 둔 것을 사용)."""
    return db_module.SessionLocal()


def _checkin_rows(user_id: int):
    session = _db_session()
    try:
        return (
            session.query(CheckIn)
            .filter(CheckIn.user_id == user_id)
            .order_by(CheckIn.id)
            .all()
        )
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 기존 async 테스트: /tables 는 체크인 없이도 동작해야 한다
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# 체크인 async 전체 플로우
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_async_checkin_full_flow():
    """체크인 → 상태 조회 → 체크아웃 전체 플로우를 async 클라이언트로 검증한다."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = await _register_and_login(client, _unique_email("async_checkin"))

        before = await client.get("/checkin/status", headers=headers)
        assert before.status_code == 200, before.text
        assert before.json()["is_checked_in"] is False

        created = await client.post("/checkin", json={"location_code": "company-12f"}, headers=headers)
        assert created.status_code == 201, created.text

        after = await client.get("/checkin/status", headers=headers)
        assert after.status_code == 200, after.text
        payload = after.json()
        assert payload["is_checked_in"] is True
        assert payload["location_code"] == "company-12f"
        assert payload["checked_in_at"] is not None

        checkout = await client.request("DELETE", "/checkin/checkout", headers=headers)
        assert checkout.status_code == 200, checkout.text
        assert checkout.json()["deactivated_count"] == 1

        final = await client.get("/checkin/status", headers=headers)
        assert final.json()["is_checked_in"] is False


# ---------------------------------------------------------------------------
# 인증 / 입력값 검증
# ---------------------------------------------------------------------------
def test_checkin_endpoints_require_auth(client):
    """체크인 계열 엔드포인트는 인증 없이는 401."""
    assert client.post("/checkin", json={"location_code": "company-12f"}).status_code == 401
    assert client.get("/checkin/status").status_code == 401
    assert client.delete("/checkin/checkout").status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"location_code": ""},
        {"location_code": "   "},
        {},
    ],
)
def test_checkin_rejects_empty_location_code(client, auth_headers, payload):
    """빈 location_code(공백만 포함)나 누락은 422."""
    resp = client.post("/checkin", json=payload, headers=auth_headers)
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY, resp.text


def test_checkin_rejects_invalid_token(client):
    """위조된 토큰은 401."""
    resp = client.post(
        "/checkin",
        json={"location_code": "company-12f"},
        headers={"Authorization": "Bearer not-a-real-token"},
    )
    assert resp.status_code == 401, resp.text


# ---------------------------------------------------------------------------
# 체크인 / 상태 / 체크아웃
# ---------------------------------------------------------------------------
def test_status_is_false_before_checkin(client, auth_headers):
    resp = client.get("/checkin/status", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "is_checked_in": False,
        "location_code": None,
        "checked_in_at": None,
        "expires_at": None,
    }


def test_checkin_creates_active_checkin_with_4h_expiry(client, auth_headers, test_user):
    resp = client.post("/checkin", json={"location_code": "company-12f"}, headers=auth_headers)
    assert resp.status_code == status.HTTP_201_CREATED, resp.text
    body = resp.json()

    assert body["id"] > 0
    assert body["user_id"] == test_user.id
    assert body["location_code"] == "company-12f"
    assert body["is_active"] is True

    checked_in_at = datetime.fromisoformat(body["checked_in_at"])
    expires_at = datetime.fromisoformat(body["expires_at"])
    assert expires_at - checked_in_at == timedelta(hours=CHECKIN_TTL_HOURS)

    status_resp = client.get("/checkin/status", headers=auth_headers)
    assert status_resp.status_code == 200, status_resp.text
    status_body = status_resp.json()
    assert status_body["is_checked_in"] is True
    assert status_body["location_code"] == "company-12f"
    assert status_body["checked_in_at"] == body["checked_in_at"]
    assert status_body["expires_at"] == body["expires_at"]


def test_checkin_trims_whitespace(client, auth_headers):
    resp = client.post("/checkin", json={"location_code": "  company-12f  "}, headers=auth_headers)
    assert resp.status_code == 201, resp.text
    assert resp.json()["location_code"] == "company-12f"


def test_recheckin_at_new_location_deactivates_previous(client, auth_headers, test_user):
    """다른 위치로 재체크인하면 이전 체크인은 비활성화되고 새 위치만 유효하다."""
    first = client.post("/checkin", json={"location_code": "company-12f"}, headers=auth_headers)
    assert first.status_code == 201, first.text

    second = client.post("/checkin", json={"location_code": "company-13f"}, headers=auth_headers)
    assert second.status_code == 201, second.text

    status_body = client.get("/checkin/status", headers=auth_headers).json()
    assert status_body["is_checked_in"] is True
    assert status_body["location_code"] == "company-13f"
    assert status_body["checked_in_at"] == second.json()["checked_in_at"]

    rows = _checkin_rows(test_user.id)
    assert len(rows) == 2
    active_rows = [row for row in rows if row.is_active]
    assert len(active_rows) == 1
    assert active_rows[0].location_code == "company-13f"


def test_checkout_deactivates_and_status_becomes_false(client, auth_headers, test_user):
    assert client.post("/checkin", json={"location_code": "company-12f"}, headers=auth_headers).status_code == 201

    checkout = client.delete("/checkin/checkout", headers=auth_headers)
    assert checkout.status_code == 200, checkout.text
    assert checkout.json()["deactivated_count"] == 1
    assert checkout.json()["is_checked_in"] is False

    assert client.get("/checkin/status", headers=auth_headers).json()["is_checked_in"] is False
    assert all(not row.is_active for row in _checkin_rows(test_user.id))

    # 이미 체크아웃한 상태에서 다시 호출해도 200 이고 처리 건수는 0
    again = client.delete("/checkin/checkout", headers=auth_headers)
    assert again.status_code == 200, again.text
    assert again.json()["deactivated_count"] == 0


def test_checkout_only_affects_own_checkins(client, auth_headers):
    """체크아웃은 다른 사용자의 체크인을 건드리지 않는다."""
    other = client.post(
        "/auth/register",
        json={"email": _unique_email("other"), "password": "test123", "full_name": "다른 사용자"},
    )
    assert other.status_code == 201, other.text
    other_id = other.json()["id"]
    login = client.post(
        "/auth/login",
        data={"username": other.json()["email"], "password": "test123"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert login.status_code == 200, login.text
    other_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    assert client.post("/checkin", json={"location_code": "company-12f"}, headers=auth_headers).status_code == 201
    assert client.post("/checkin", json={"location_code": "company-12f"}, headers=other_headers).status_code == 201

    checkout = client.delete("/checkin/checkout", headers=auth_headers)
    assert checkout.status_code == 200, checkout.text
    assert checkout.json()["deactivated_count"] == 1

    assert client.get("/checkin/status", headers=auth_headers).json()["is_checked_in"] is False
    assert client.get("/checkin/status", headers=other_headers).json()["is_checked_in"] is True

    session = _db_session()
    try:
        rows = session.query(CheckIn).filter(CheckIn.user_id == other_id).all()
        assert len(rows) == 1 and rows[0].is_active is True
    finally:
        session.close()


def test_status_ignores_expired_checkin(client, auth_headers, test_user):
    """만료된 체크인은 활성 플래그가 남아 있어도 is_checked_in=False 로 본다."""
    now = datetime.utcnow()
    session = _db_session()
    try:
        session.add(
            CheckIn(
                user_id=test_user.id,
                location_code="company-12f",
                checked_in_at=now - timedelta(hours=CHECKIN_TTL_HOURS + 1),
                expires_at=now - timedelta(minutes=30),
                is_active=True,
            )
        )
        session.commit()
    finally:
        session.close()

    resp = client.get("/checkin/status", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_checked_in"] is False

    # 만료된 체크인 뒤에 다시 체크인하면 새 체크인이 유효하다.
    fresh = client.post("/checkin", json={"location_code": "company-13f"}, headers=auth_headers)
    assert fresh.status_code == 201, fresh.text
    assert client.get("/checkin/status", headers=auth_headers).json()["location_code"] == "company-13f"


def test_tables_and_other_endpoints_still_work_without_checkin(client, auth_headers):
    """체크인을 하지 않아도 기존 엔드포인트는 그대로 동작한다(회귀 방지)."""
    created = client.post(
        "/tables",
        json={"name": "No-Checkin-Table", "capacity": 2, "location_code": "company-12f"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text

    listing = client.get("/tables", headers=auth_headers)
    assert listing.status_code == 200, listing.text
    assert [t["name"] for t in listing.json()] == ["No-Checkin-Table"]

    menus = client.get("/menus/")
    assert menus.status_code == 200, menus.text
