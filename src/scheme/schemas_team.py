from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class TeamRole(str, Enum):
    employee = "employee"
    manager = "manager"


class TeamSchema(BaseModel):
    id: int
    name: str


class UpdateTeamMemberRoleSchema(BaseModel):
    role: TeamRole


class AddTeamMemberSchema(BaseModel):
    user_id: int
    role: TeamRole = TeamRole.employee


class TeamMemberSchema(BaseModel):
    team: TeamSchema
    role: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class CurrentTeamSchema(BaseModel):
    id: int
    name: str
    role: Optional[str] = None


class TeamUserShortSchema(BaseModel):
    id: int
    email: str


class TeamMemberResponseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    user: TeamUserShortSchema


class TeamResponseSchema(BaseModel):
    id: int
    name: str
    members: list[TeamMemberResponseSchema]

    model_config = ConfigDict(from_attributes=True)


class TeamConfigRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    team_id: int
    flags: list[str]
    comments_enabled: bool


class TeamConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comments_enabled: StrictBool


class JoinedTeam(BaseModel):
    id: int
    team_id: int
    user_id: int
    role: TeamRole


class TeamPermissionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=False)

    move: StrictBool | None = Field(default=None, alias="team.task.position.update")
    favorite: StrictBool | None = Field(default=None, alias="team.task.favorite.team.manage")

    @model_validator(mode="after")
    def require_changes(self):
        if not self.model_fields_set:
            raise ValueError("Provide at least one team permission")
        return self


class TeamPermissionRead(BaseModel):
    team_id: int
    role: TeamRole
    user_id: int | None
    overrides: dict[str, bool]
    effective: dict[str, bool]
