from collections.abc import Iterable

from src.exceptions import exceptions as c_exp
from src.logger.logger import logger
from src.scheme.schemas_team import TeamRole
from src.models.model_tasks import TeamTaskStage
from src.scheme.schemas_task_stage import (
    StageCreate, StageSchemaRead, StageSchema, BoardRead, TransitionsConfigRead, UpdateStageRename,
    StageType, TransitionItem, TransitionReplaceRequest, StageMove, StageOrderRequest,
)
from src.database.database import RedisStageService


class StageManagementService:
    """
    Manages a team's workflow definition. TaskService consumes the configured
    transition graph when validating an individual task's stage change.
    """

    def __init__(self, repo, context=None):
        self.repo = repo
        self.ctx = context

    @staticmethod
    def validate_structure(stages: list[TeamTaskStage]) -> None:
        """
        O(n) validation. The list must already be ordered by position.
        """
        if len(stages) < 2:
            raise c_exp.InvalidWorkflowStructureError("Workflow needs OPEN and END")

        if stages[0].stage_type != StageType.OPEN:
            raise c_exp.InvalidWorkflowStructureError("Position 0 must be OPEN")

        if stages[-1].stage_type != StageType.END:
            raise c_exp.InvalidWorkflowStructureError("Last position must be END")

        open_count = 0
        end_count = 0

        for expected_position, stage in enumerate(stages):
            if stage.position != expected_position:
                raise c_exp.InvalidWorkflowStructureError(
                    f"Expected position {expected_position}, got {stage.position}"
                )

            if stage.stage_type == StageType.OPEN:
                open_count += 1
                if expected_position != 0:
                    raise c_exp.InvalidWorkflowStructureError("OPEN must be first")

            elif stage.stage_type == StageType.END:
                end_count += 1
                if expected_position != len(stages) - 1:
                    raise c_exp.InvalidWorkflowStructureError("END must be last")

            elif stage.stage_type != StageType.MIDDLE:
                raise c_exp.InvalidWorkflowStructureError("Unknown stage type")

        if open_count != 1 or end_count != 1:
            raise c_exp.InvalidWorkflowStructureError("Exactly one OPEN and one END required")

    async def get_stages_by_team_id(self):

        await self.ctx.require_admin_or_team_role_or_executor(
            team_role={TeamRole.manager, TeamRole.employee}
        )
        team_id = self.ctx.scope.team_id

        stages = await self.repo.get(team_id)
        if not stages:
            logger.warning(f"Team no found with ID: {team_id}")
            raise c_exp.TeamNotFoundError()

        return StageSchema(
            team_id=team_id,
            stages=[StageSchemaRead.from_orm_stage(stage) for stage in stages],
        )

    async def get_stages_id_by_team_id(self):

        await self.ctx.require_admin_or_team_role_or_executor(
            team_role={TeamRole.manager, TeamRole.employee}
        )
        team_id = self.ctx.scope.team_id
        stage_id = self.ctx.scope.stage_id
        result = await self.repo.get_stage_id(team_id=team_id, stage_id=stage_id)

        if result is None:
            logger.warning(f"Stage {stage_id} not found")
            raise c_exp.StageNotFoundError(f"Stage {stage_id} not found")

        return StageSchemaRead.from_orm_stage(result)

    async def create_middle_stage(self, data: StageCreate) -> StageSchemaRead:

        team_id = self.ctx.scope.team_id

        permission_check = await self.ctx.require_admin_or_team_role_or_executor()
        is_privileged = permission_check.is_admin or permission_check.is_team_role

        if is_privileged:

            result_team = await self.repo.check_team(team_id)
            if not result_team:
                logger.warning(f"Team no found with ID: {team_id}")
                raise c_exp.TeamNotFoundError()

            stages = await self.repo.get(team_id)
            if not stages:
                logger.warning("Stage not found")
                raise c_exp.StageNotFoundError()

            self.validate_structure(stages)

            end_position = stages[-1].position
            position = (
                end_position if data.position is None else data.position
            )

            # Valid insertion points are after OPEN and at/before END.
            if not 1 <= position <= end_position:
                raise c_exp.InvalidStageOperationError(
                    "MIDDLE can only be inserted after OPEN and before END"
                )

            await self.repo.update_positions_up(team_id, position)

            stage = TeamTaskStage(
                team_id=team_id,
                name=data.name,
                stage_type=StageType.MIDDLE,
                position=position,
            )

            saved = await self.repo.create(stage=stage)
            logger.info("Stage created: stage_id=%s", saved.id)
            return saved

    async def move_middle_stage(self, data: StageMove) -> StageSchema:
        team_id = self.ctx.scope.team_id
        await self.ctx.require_admin_or_team_role_or_executor()

        if not await self.repo.check_team(team_id):
            raise c_exp.TeamNotFoundError()

        stages = await self.repo.get(team_id)
        self.validate_structure(stages)

        stage = next((s for s in stages if s.id == self.ctx.scope.stage_id), None)

        if stage is None:
            raise c_exp.StageNotFoundError()

        if (stage.stage_type != StageType.MIDDLE
                or not 1 <= data.position < stages[-1].position):
            raise c_exp.InvalidStageOperationError("Only MIDDLE positions can be moved")

        await self.repo.move_middle(team_id, stage.id, stage.position, data.position)
        return await self.get_stages_by_team_id()

    async def replace_stage_order(self, data: StageOrderRequest) -> StageSchema:
        team_id = self.ctx.scope.team_id
        await self.ctx.require_admin_or_team_role_or_executor()
        if not await self.repo.check_team(team_id):
            raise c_exp.TeamNotFoundError()

        stages = await self.repo.get(team_id)
        self.validate_structure(stages)
        current = [stage.id for stage in stages]
        desired = data.stage_ids

        if current == desired:
            return StageSchema(team_id=team_id, stages=[
                StageSchemaRead.model_validate(stage) for stage in stages
            ])

        if data.expected_stage_ids != current:
            raise c_exp.StageOrderConflictError()

        if set(desired) != set(current):
            raise c_exp.InvalidStageOperationError("Include every active team stage exactly once")
        if desired[0] != current[0] or desired[-1] != current[-1]:
            raise c_exp.InvalidStageOperationError("OPEN must be first and END last")

        positions = {
            stage_id: position
            for position, stage_id in enumerate(desired)
            if stage_id != current[position]
        }
        reordered = await self.repo.replace_order(team_id, positions)
        return StageSchema(team_id=team_id, stages=[
            StageSchemaRead.model_validate(stage) for stage in reordered
        ])

    async def update_name_stage(
            self, data: UpdateStageRename
    ) -> StageSchemaRead:

        team_id = self.ctx.scope.team_id
        stage_id = self.ctx.scope.stage_id

        permission_check = await self.ctx.require_admin_or_team_role_or_executor()
        is_privileged = permission_check.is_admin or permission_check.is_team_role

        if is_privileged:

            result_team = await self.repo.check_team(team_id)
            if not result_team:
                logger.warning(f"Team no found with ID: {team_id}")
                raise c_exp.TeamNotFoundError()

            stage = await self.repo.get_stage_id(team_id, stage_id)
            if stage is None:
                logger.warning(f"Stage {stage_id} not found")
                raise c_exp.StageNotFoundError(f"Stage {stage_id} not found")

            stage.name = data.name
            return await self.repo.update(data=stage)

    async def delete_middle_stage(self):

        team_id = self.ctx.scope.team_id
        stage_id = self.ctx.scope.stage_id
        redis = RedisStageService(redis=self.ctx.redis)

        permission_check = await self.ctx.require_admin_or_team_role_or_executor()
        is_privileged = permission_check.is_admin or permission_check.is_team_role

        if is_privileged:
            result_team = await self.repo.check_team(team_id)
            if not result_team:
                logger.warning(f"Team no found with ID: {team_id}")
                raise c_exp.TeamNotFoundError()

            result = await self.repo.get_stage_id(team_id, stage_id)

            if result is None:
                logger.warning(f"Stage {stage_id} not found")
                raise c_exp.StageNotFoundError(f"Stage {stage_id} not found")

            if result.stage_type != StageType.MIDDLE:
                raise c_exp.InvalidStageOperationError("OPEN and END cannot be deleted")

            task_count = await self.repo.get_count_tasks_by_stage(
                team_id=team_id,
                stage_id=stage_id,
            )
            if task_count:
                raise c_exp.StageInUseError(
                    f"Cannot delete stage {stage_id}: {task_count} task(s) use it"
                )

            deleted_position = result.position
            await self.repo.delete_stage_transitions(team_id, stage_id)
            await self.repo.delete(result)
            await self.repo.update_positions_down(team_id, deleted_position)
            await redis.invalidate_team_transitions(team_id)

            return {"message": "Stage deleted"}

    async def _load_transitions(self, team_id: int) -> list[dict]:
        result = await self.repo.get_list_transitions(team_id)
        return [
            TransitionItem.model_validate(item).model_dump(mode="json")
            for item in result.scalars().all()
        ]

    async def get_transitions(self) -> TransitionsConfigRead:
        board = await self.get_board_config()
        return TransitionsConfigRead(team_id=board.team_id, transitions=board.transitions)

    async def get_board_config(self) -> BoardRead:
        permission = await self.ctx.require_admin_or_team_role_or_executor(
            team_role={TeamRole.manager, TeamRole.employee}
        )
        team_id = self.ctx.scope.team_id
        privileged = permission.is_admin or permission.is_manager

        stages = await self.repo.get(team_id)
        redis = RedisStageService(self.ctx.redis)

        async def loader() -> list[dict]:
            return await self._load_transitions(team_id)

        matrix = await redis.get_team_transitions(team_id, loader)
        end_id = stages[-1].id
        matrix = [
            dict(item, requires_privilege=True)
            if end_id in (item["from_stage_id"], item["to_stage_id"])
            else item for item in matrix
        ]
        return BoardRead(
            team_id=team_id,
            is_privileged=privileged,
            stages=[StageSchemaRead.model_validate(stage) for stage in stages],
            transitions=[
                item for item in matrix
                if privileged or not item["requires_privilege"]
            ],
        )

    async def replace_transitions(
        self, transitions: Iterable[TransitionItem]
    ) -> TransitionsConfigRead:
        team_id = self.ctx.scope.team_id
        await self.ctx.require_admin_or_team_role_or_executor()
        if not await self.repo.check_team(team_id):
            raise c_exp.TeamNotFoundError()
        items = TransitionReplaceRequest(transitions=list(transitions)).transitions
        stages = await self.repo.get(team_id)
        valid_ids = {stage.id for stage in stages}
        end_ids = {stage.id for stage in stages if stage.stage_type == StageType.END}
        normalized = []
        for item in items:
            if not {item.from_stage_id, item.to_stage_id} <= valid_ids:
                raise c_exp.StageNotFoundError()
            normalized.append((item.from_stage_id, item.to_stage_id,
                               item.requires_privilege or bool(end_ids & {item.from_stage_id, item.to_stage_id})))
        result = await self.repo.get_transitions(team_id, normalized)
        await RedisStageService(self.ctx.redis).invalidate_team_transitions(team_id)
        return TransitionsConfigRead(
            team_id=team_id,
            transitions=[TransitionItem.model_validate(item)
                         for item in result.scalars().all()],
        )
