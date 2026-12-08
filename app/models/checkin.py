from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.database import Base


class CheckIn(Base):
    """사용자 체크인 기록.

    GPS 없이 location_code(예: "company-12f")로 같은 공간에 있다는 것만 표시한다.
    체크인은 expires_at 까지 유효하고, 사용자가 다시 체크인하면 이전 체크인은
    is_active=False 로 비활성화된다.
    """

    __tablename__ = "checkins"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    location_code = Column(String, nullable=False, index=True)
    checked_in_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)

    user = relationship("User", back_populates="checkins")

    def __repr__(self) -> str:
        return f"<CheckIn user_id={self.user_id} location={self.location_code}>"
