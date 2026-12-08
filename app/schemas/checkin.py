from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CheckInCreate(BaseModel):
    """체크인 요청."""

    location_code: str = Field(
        min_length=1,
        max_length=100,
        description='체크인할 공간 코드. 예: "company-12f"',
        examples=["company-12f"],
    )

    @field_validator("location_code")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        # 공백만 있는 값("   ")도 빈 값으로 본다.
        value = value.strip()
        if not value:
            raise ValueError("location_code must not be empty")
        return value


class CheckInResponse(BaseModel):
    """체크인 응답."""

    id: int
    user_id: int
    location_code: str
    checked_in_at: datetime
    expires_at: datetime
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class CheckInStatus(BaseModel):
    """현재 체크인 상태."""

    is_checked_in: bool
    location_code: Optional[str] = None
    checked_in_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class CheckOutResponse(BaseModel):
    """체크아웃 응답."""

    message: str
    deactivated_count: int
    is_checked_in: bool = False
