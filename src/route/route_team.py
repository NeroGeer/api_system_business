from typing import Annotated

from fastapi import APIRouter, Depends

from src.core.context.context_repository import ContextRepository
from src.core.context.context_service import ContextService
from src.repositories.team_repository import TeamRepository
from src.repositories.activity_repository import ActivityRepository
from src.repositories.user_repository import UserRepository
from src.scheme.schemas_task import ActivityRead, WorkloadRead, WorkloadData
from src.services.user_service import UserService
from src.services.activity_service import ActivityService
from src.services.team_service import TeamService
from src.scheme.schemas_team import (
    TeamRole, TeamPermissionRead, TeamPermissionPatch,
    AddTeamMemberSchema,
    TeamMemberResponseSchema,
    TeamResponseSchema,
    UpdateTeamMemberRoleSchema,
)
from src.core.context.base_context import BaseContext, build_context_with_filters, build_service


route_team = APIRouter(
    prefix="/teams",
    tags=["Teams"],
)


@route_team.get(
    "/{team_id}/", status_code=200, response_model=TeamResponseSchema
)
async def get_team(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
        role: TeamRole | None = None,
):
    serv_fact = build_service(repository_cls=TeamRepository, service_cls=TeamService,
                              session=ctx.session, ctx=ctx)
    result = await serv_fact.get_members_team(role=role)
    return result


@route_team.get(
    "/{team_id}/members", status_code=200, response_model=TeamResponseSchema
)
async def get_member_team(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
        role: TeamRole | None = None,
):
    serv_fact = build_service(repository_cls=TeamRepository, service_cls=TeamService,
                              session=ctx.session, ctx=ctx)

    return await serv_fact.get_members_team(role=role)


@route_team.get("/{team_id}/audit", response_model=list[ActivityRead])
async def audit_team(
    ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
    author_id: int | None = None,
):
    serv_fact = build_service(repository_cls=ActivityRepository, service_cls=ActivityService,
                              session=ctx.session, ctx=ctx)
    return await serv_fact.audit(author_id=author_id)


@route_team.get("/{team_id}/notifications", response_model=list[ActivityRead])
async def notifications_team(
    ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
    author_id: int | None = None,
):
    serv_fact = build_service(repository_cls=ActivityRepository, service_cls=ActivityService,
                              session=ctx.session, ctx=ctx)
    return await serv_fact.notifications(author_id=author_id)


@route_team.get("/{team_id}/tasks/{task_id}/history", response_model=list[ActivityRead])
async def history_task_team(
    ctx: Annotated[BaseContext,Depends(build_context_with_filters())],
    author_id: int | None = None,
):
    serv_fact = build_service(repository_cls=ActivityRepository, service_cls=ActivityService,
                              session=ctx.session, ctx=ctx)
    return await serv_fact.history(author_id=author_id)


@route_team.get("/{team_id}/reports/workload", response_model=list[WorkloadRead])
async def workload(
    ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
    data: WorkloadData
):
    serv_fact = build_service(repository_cls=ActivityRepository, service_cls=ActivityService,
                              session=ctx.session, ctx=ctx)
    return await serv_fact.workload(data=data)


@route_team.post("/{team_id}/members", status_code=201, response_model=TeamMemberResponseSchema)
async def add_member_team(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
        data: AddTeamMemberSchema,
):
    serv_fact = build_service(service_cls=UserService, repository_cls=UserRepository, session=ctx.session)
    await serv_fact.get_user_id(data.user_id)

    serv_fact = build_service(repository_cls=TeamRepository, service_cls=TeamService,
                              session=ctx.session, ctx=ctx)
    result = await serv_fact.add_members_team(data=data)
    return result


@route_team.patch(
    "/{team_id}/members/{user_id}",
    status_code=200,
    response_model=TeamMemberResponseSchema,
)
async def update_member_role_in_team_by_id(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
        data: UpdateTeamMemberRoleSchema,
):
    serv_fact = build_service(repository_cls=TeamRepository, service_cls=TeamService,
                              session=ctx.session, ctx=ctx)
    result = await serv_fact.update_member_role(data=data)
    return result


@route_team.delete("/{team_id}/members/{user_id}", status_code=204)
async def remove_member(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
):
    serv_fact = build_service(repository_cls=TeamRepository, service_cls=TeamService,
                              session=ctx.session, ctx=ctx)
    await serv_fact.delete_team_member()
    return {"status": "deleted"}


@route_team.get("/{team_id}/roles/{role}/permissions", response_model=TeamPermissionRead)
async def role_permissions(ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
                           role: TeamRole,):
    serv_fact = build_service(repository_cls=ContextRepository,
                              service_cls=ContextService, session=ctx.session, ctx=ctx)
    return await serv_fact.manage(role=role)


@route_team.patch("/{team_id}/roles/{role}/permissions", response_model=TeamPermissionRead)
async def change_role_permissions(ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
                                  role: TeamRole, data: TeamPermissionPatch,):
    serv_fact = build_service(repository_cls=ContextRepository,
                              service_cls=ContextService, session=ctx.session, ctx=ctx)
    return await serv_fact.manage(role=role, data=data)


@route_team.get("/{team_id}/members/{user_id}/permissions", response_model=TeamPermissionRead)
async def member_permissions(ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
                             user_id: int,):
    serv_fact = build_service(repository_cls=ContextRepository,
                              service_cls=ContextService, session=ctx.session, ctx=ctx)
    return await serv_fact.manage(user_id=user_id)


@route_team.patch("/{team_id}/members/{user_id}/permissions", response_model=TeamPermissionRead)
async def change_member_permissions(ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
                                    user_id: int, data: TeamPermissionPatch,):
    serv_fact = build_service(repository_cls=ContextRepository,
                              service_cls=ContextService, session=ctx.session, ctx=ctx)
    return await serv_fact.manage(user_id=user_id, data=data)
