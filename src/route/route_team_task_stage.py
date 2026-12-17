from typing import Annotated

from fastapi import APIRouter, Depends

from src.repositories.task_stage_repository import StageRepository
from src.services.task_stage_services import StageManagementService
from src.scheme.schemas_task_stage import (
    StageSchema,
    StageSchemaRead,
    StageCreate,
    StageMove,
    StageOrderRequest,
    UpdateStageRename,
    BoardRead,
    TransitionsConfigRead,
    TransitionReplaceRequest,
)
from src.core.context.base_context import (
    BaseContext,
    build_context_with_filters,
    build_service)

route_stage = APIRouter(prefix="/api/teams/{team_id}/stage", tags=["Stage"])


@route_stage.get("", status_code=200, response_model=StageSchema)
async def get_all_stage(
        ctx: Annotated[
            BaseContext,
            Depends(build_context_with_filters())
        ],
):
    serv_fact = build_service(repository_cls=StageRepository,
                              service_cls=StageManagementService,
                              session=ctx.session,
                              ctx=ctx)
    return await serv_fact.get_stages_by_team_id()


@route_stage.get("/board", response_model=BoardRead)
async def get_board_config(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
):
    serv_fact = build_service(StageRepository, StageManagementService, ctx.session, ctx)
    return await serv_fact.get_board_config()


@route_stage.get("/transitions", response_model=TransitionsConfigRead)
async def get_stage_transitions(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
):
    serv_fact = build_service(StageRepository, StageManagementService, ctx.session, ctx)
    return await serv_fact.get_transitions()


@route_stage.get("/{stage_id}", status_code=200, response_model=StageSchemaRead)
async def get_stage_by_id(
        ctx: Annotated[
            BaseContext,
            Depends(build_context_with_filters())
        ],
):
    serv_fact = build_service(repository_cls=StageRepository,
                              service_cls=StageManagementService,
                              session=ctx.session,
                              ctx=ctx)
    return await serv_fact.get_stages_id_by_team_id()


@route_stage.post("/create-stage", status_code=201, response_model=StageSchemaRead)
async def create_new_stage(
        ctx: Annotated[
            BaseContext,
            Depends(build_context_with_filters())
        ],
        data: StageCreate,
):
    serv_fact = build_service(repository_cls=StageRepository,
                              service_cls=StageManagementService,
                              session=ctx.session,
                              ctx=ctx)
    return await serv_fact.create_middle_stage(data=data)


@route_stage.patch("/update-stage/{stage_id}", status_code=200, response_model=StageSchemaRead)
async def update_task_by_id(
        ctx: Annotated[
            BaseContext,
            Depends(build_context_with_filters())
        ],
        data: UpdateStageRename,
):
    serv_fact = build_service(repository_cls=StageRepository,
                              service_cls=StageManagementService,
                              session=ctx.session,
                              ctx=ctx)
    return await serv_fact.update_name_stage(data=data)


@route_stage.patch("/{stage_id}/position", response_model=StageSchema)
async def move_stage(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
        data: StageMove,
):
    serv_fact = build_service(repository_cls=StageRepository,
                              service_cls=StageManagementService,
                              session=ctx.session,
                              ctx=ctx)
    return await serv_fact.move_middle_stage(data)


@route_stage.delete("/delete-stage/{stage_id}", status_code=200)
async def delete_stage_by_id(
        ctx: Annotated[
            BaseContext,
            Depends(build_context_with_filters())
        ],
):
    serv_fact = build_service(repository_cls=StageRepository,
                              service_cls=StageManagementService,
                              session=ctx.session,
                              ctx=ctx)
    return await serv_fact.delete_middle_stage()


@route_stage.put("/order", response_model=StageSchema)
async def replace_stage_order(
        ctx: Annotated[BaseContext, Depends(build_context_with_filters())],
        data: StageOrderRequest,
):
    serv_fact = build_service(repository_cls=StageRepository,
                              service_cls=StageManagementService,
                              session=ctx.session,
                              ctx=ctx)
    return await serv_fact.replace_stage_order(data)


@route_stage.put("/transitions", response_model=TransitionsConfigRead)
async def replace_transitions_task_stage(
        ctx: Annotated[
            BaseContext,
            Depends(build_context_with_filters())
        ],
        data: TransitionReplaceRequest,
):
    serv_fact = build_service(repository_cls=StageRepository,
                              service_cls=StageManagementService,
                              session=ctx.session,
                              ctx=ctx)
    return await serv_fact.replace_transitions(transitions=data.transitions)
