from datetime import datetime, timezone

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    field_validator,
)


class UserRegister(BaseModel):
    model_config = ConfigDict(
        extra="forbid"
    )

    email: EmailStr

    password: SecretStr = Field(
        min_length=8,
        max_length=128,
    )

    nickname: str = Field(
        min_length=1,
        max_length=50,
    )

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        if isinstance(value, str):
            return value.strip().lower()

        return value

    @field_validator("email")
    @classmethod
    def validate_email_length(cls, value):
        if len(value) > 255:
            raise ValueError(
                "이메일은 255자 이하여야 합니다."
            )

        return value

    @field_validator("nickname", mode="before")
    @classmethod
    def normalize_nickname(cls, value):
        if isinstance(value, str):
            return value.strip()

        return value


class UserResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True
    )

    id: int
    email: EmailStr
    nickname: str
    created_at: datetime
    updated_at: datetime

    @field_validator(
        "created_at",
        "updated_at",
        mode="after",
    )
    @classmethod
    def convert_to_utc(cls, value: datetime):
        if value.tzinfo is None:
            return value.replace(
                tzinfo=timezone.utc
            )

        return value.astimezone(timezone.utc)