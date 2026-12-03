from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    field_validator,
)


class UserLogin(BaseModel):
    model_config = ConfigDict(
        extra="forbid"
    )

    email: EmailStr

    password: SecretStr = Field(
        min_length=8,
        max_length=128,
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


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int