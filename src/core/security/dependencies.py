from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.orm import lazyload, selectinload

from src.database.config import settings
from src.database.database import SessionDep
from src.exceptions import exceptions as c_exp
from src.logger.logger import logger
from src.models.model_user import Role, User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/users/login")


async def get_current_user(session: SessionDep, token: str = Depends(oauth2_scheme)):
    """
    Author: NeroGeer
    GitHub: https://github.com/NeroGeer
    License: MIT

    Gets the current user by JWT access token.

    Args:
        session (SessionDep): Асинхронная сессия БД.
        token (str): JWT токен, полученный из Authorization header.

    Returns:
        User: Объект пользователя из базы данных.

    Raises:
        HTTPException (401): Если токен невалидный, просрочен или пользователь не найден.
    """
    logger.debug("Attempting to decode access token")
    try:
        payload = jwt.decode(
            token, settings.jwt.secret_key, algorithms=[settings.jwt.algorithm],
            options={"require_exp": True, "require_sub": True},
        )

        logger.debug("Token successfully decoded")

        if not payload or payload.get("type") != "access":
            logger.warning("Invalid token type")
            raise c_exp.InvalidAccessTokenError("Invalid token, no have access")

        user_id = payload.get("sub")
        if user_id is None:
            logger.warning("Token missing subject (sub)")
            raise c_exp.InvalidSubTokenError("Invalid token, no have sub")

        try:
            user_id = int(user_id)
        except (TypeError, ValueError) as e:
            raise c_exp.InvalidSubTokenError("Token subject must be an integer") from e
        logger.debug(f"Token belongs to user_id={user_id}")

    except JWTError as e:
        logger.warning(f"JWT decode error: {e}")
        raise c_exp.InvalidAccessTokenError(f"JWT decode error: {e}")

    user = await get_user_by_id(session=session, user_id=user_id)

    if not user:
        logger.warning(f"User not found for user_id={user_id}")
        raise c_exp.UserNotFoundError()
    if not user.is_active:
        logger.warning(f"Inactive user attempted access: user_id={user_id}")
        raise c_exp.ForbiddenError("User account is inactive")

    logger.info(f"Authenticated user_id={user_id}")
    return user


async def get_user_by_id(session: SessionDep, user_id: int) -> User | None:
    stmt = (
        select(User)
        .options(
            lazyload(User.created_meetings),
            lazyload(User.meeting_participations),
            selectinload(User.roles)
            .selectinload(Role.permissions)
        )
        .where(User.id == user_id)
    )

    result = await session.scalar(stmt)
    return result
