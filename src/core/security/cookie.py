from fastapi import Response

from src.database.config import settings


def set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=settings.app.cookie_secure,
        samesite="lax",
        max_age=60 * 60 * 24 * settings.jwt.refresh_expire_days,
    )


def delete_refresh_cookie(response: Response) -> None:
    response.delete_cookie(key="refresh_token")


def set_access_cookie(response: Response, access_token: str) -> None:
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=settings.app.cookie_secure,
        samesite="lax",
        max_age=60 * settings.jwt.access_expire_min,
    )


def delete_access_cookie(response: Response) -> None:
    response.delete_cookie(key="access_token")
