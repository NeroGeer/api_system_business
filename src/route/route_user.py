from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, Header
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.security.utils import get_authorization_scheme_param

from src.core.context.base_context import (
    BaseContext,
    UserFilter,
    build_context_with_filters,
    build_service,
)
from src.core.security import cookie
from src.core.security.throttle import AuthThrottle
from src.database.database import SessionDep
from src.repositories.refresh_token_repository import RefreshTokenRepo
from src.repositories.team_repository import TeamRepository
from src.repositories.task_repository import TaskRepository
from src.services.task_service import TaskService
from src.scheme.schemas_task import TaskSchema
from src.repositories.user_repository import UserRepository
from src.scheme.schemas_team import JoinedTeam
from src.scheme.schemas_user import (
    CreateUserScheme,
    LoginUserScheme,
    OutCreateUserScheme,
    UpdateUserScheme,
)
from src.services.refresh_token_service import RefreshTokenService
from src.services.team_service import TeamService
from src.services.user_service import UserService

route_user = APIRouter(
    prefix="/users",
    tags=["User"],
)
PostKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1,
                                       max_length=128, pattern=r"\S", )]


@route_user.get("/me/favorites", response_model=list[TaskSchema])
async def my_favorites(ctx: Annotated[BaseContext, Depends(build_context_with_filters())]):
    serv_fact = build_service(repository_cls=TaskRepository, service_cls=TaskService,
                              session=ctx.session, ctx=ctx)
    return await serv_fact.my_favorites()


@route_user.get("/me", response_model=LoginUserScheme, status_code=200)
async def get_user_me(ctx: Annotated[BaseContext, Depends(build_context_with_filters())]):
    serv_fact = build_service(repository_cls=UserRepository, service_cls=UserService,
                              session=ctx.session, ctx=ctx)
    result = await serv_fact.profile()
    return result


@route_user.post("/register", status_code=201, response_model=OutCreateUserScheme)
async def create_user(data: CreateUserScheme, session: SessionDep, idempotency_key: PostKey = None):
    serv_fact = build_service(repository_cls=UserRepository, service_cls=UserService, session=session)
    return await serv_fact.create_user(data=data, key=idempotency_key)


@route_user.post("/login", status_code=200)
async def user_login(
    request: Request,
    response: Response,
    session: SessionDep,
    form: OAuth2PasswordRequestForm = Depends(),
    idempotency_key: PostKey = None,
):
    serv_fact = build_service(service_cls=UserService, repository_cls=UserRepository, session=session)
    throttle = AuthThrottle(session, request)
    key = await throttle.login(form.username)
    user = await serv_fact.login(form=form)
    await throttle.success(key)

    serv_token = build_service(
        service_cls=RefreshTokenService, repository_cls=RefreshTokenRepo, session=session
    )
    tokens = await serv_token.create_refresh_token(user_id=user.id, key=idempotency_key)
    access_token = tokens["access_token"]
    refresh_token = tokens["refresh_token"]
    cookie.set_refresh_cookie(response, refresh_token)
    cookie.set_access_cookie(response, access_token)

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "message": "Authorization successful",
    }


@route_user.post("/join-team", status_code=201, response_model=JoinedTeam)
async def user_join_team(
        ctx: Annotated[BaseContext[UserFilter], Depends(build_context_with_filters(UserFilter))]
):
    serv_fact = build_service(repository_cls=TeamRepository, service_cls=TeamService,
                              session=ctx.session, ctx=ctx)

    team = await serv_fact.get_team_code()
    result = await serv_fact.join_team(team)

    return result


@route_user.patch("/me", status_code=200, response_model=LoginUserScheme)
async def put_user_me(
    update_data: UpdateUserScheme,
    ctx: Annotated[BaseContext, Depends(build_context_with_filters())]
):
    serv_fact = build_service(
        repository_cls=UserRepository, service_cls=UserService, session=ctx.session, ctx=ctx
    )
    return await serv_fact.update_user(data=update_data)


@route_user.delete("/me", status_code=204)
async def delete_user_me(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())]
):
    serv_fact = build_service(repository_cls=UserRepository, service_cls=UserService, session=ctx.session, ctx=ctx)
    result = await serv_fact.delete_user()
    return result


@route_user.post("/logout", status_code=200)
async def logout(request: Request, response: Response, session: SessionDep, idempotency_key: PostKey = None):
    refresh_token = request.cookies.get("refresh_token")
    serv_token = build_service(
        service_cls=RefreshTokenService, repository_cls=RefreshTokenRepo, session=session
    )
    scheme, token = get_authorization_scheme_param(request.headers.get("authorization"))
    await serv_token.logout(refresh_token, token if scheme.lower() == "bearer" else None, key=idempotency_key)

    cookie.delete_refresh_cookie(response)
    cookie.delete_access_cookie(response)
    return {"message": "Logged out"}
