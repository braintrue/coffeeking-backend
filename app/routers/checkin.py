"""체크인 API.

GPS 없이 location_code(예: "company-12f")만으로 같은 공간에 있다는 것을 표시한다.
체크인은 4시간 동안 유효하고, 같은 사용자가 다시 체크인하면 이전 체크인은 자동으로
비활성화된다. 기존 `/tables` 등 다른 엔드포인트는 체크인을 요구하지 않는다.
"""

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.checkin import CheckIn
from app.models.core import User
from app.routers.auth import get_current_user
from app.schemas.checkin import (
    CheckInCreate,
    CheckInResponse,
    CheckInStatus,
    CheckOutResponse,
)

router = APIRouter(prefix="/checkin", tags=["checkin"])

# 체크인 유효 시간(시간 단위)
CHECKIN_TTL_HOURS = 4


def _deactivate_active_checkins(db: Session, user_id: int) -> int:
    """사용자의 활성 체크인을 모두 비활성화하고 처리한 행 수를 돌려준다."""
    return (
        db.query(CheckIn)
        .filter(CheckIn.user_id == user_id, CheckIn.is_active.is_(True))
        .update({CheckIn.is_active: False}, synchronize_session=False)
    )


def _active_checkin(db: Session, user_id: int) -> Optional[CheckIn]:
    """아직 유효한(활성 + 만료 전) 체크인을 최신순으로 하나 돌려준다."""
    return (
        db.query(CheckIn)
        .filter(
            CheckIn.user_id == user_id,
            CheckIn.is_active.is_(True),
            CheckIn.expires_at > datetime.utcnow(),
        )
        .order_by(CheckIn.checked_in_at.desc(), CheckIn.id.desc())
        .first()
    )


@router.post("", response_model=CheckInResponse, status_code=status.HTTP_201_CREATED)
def check_in(
    payload: CheckInCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """체크인. 기존 활성 체크인은 모두 비활성화하고 새 체크인을 만든다."""
    _deactivate_active_checkins(db, current_user.id)

    now = datetime.utcnow()
    checkin = CheckIn(
        user_id=current_user.id,
        location_code=payload.location_code,
        checked_in_at=now,
        expires_at=now + timedelta(hours=CHECKIN_TTL_HOURS),
        is_active=True,
    )
    db.add(checkin)
    db.commit()
    db.refresh(checkin)
    return checkin


@router.get("/status", response_model=CheckInStatus)
def get_checkin_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """현재 체크인 상태 조회. 활성·미만료 체크인이 없으면 is_checked_in=False."""
    active_checkin = _active_checkin(db, current_user.id)

    if active_checkin is None:
        return CheckInStatus(is_checked_in=False)

    return CheckInStatus(
        is_checked_in=True,
        location_code=active_checkin.location_code,
        checked_in_at=active_checkin.checked_in_at,
        expires_at=active_checkin.expires_at,
    )


@router.delete("/checkout", response_model=CheckOutResponse)
def check_out(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """체크아웃. 사용자의 활성 체크인을 모두 비활성화한다."""
    deactivated = _deactivate_active_checkins(db, current_user.id)
    db.commit()

    return CheckOutResponse(message="체크아웃 완료", deactivated_count=deactivated)
