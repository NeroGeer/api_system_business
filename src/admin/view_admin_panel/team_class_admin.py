from markupsafe import Markup
from sqladmin import ModelView
from sqladmin.filters import ForeignKeyFilter
from wtforms import BooleanField
from wtforms.widgets import CheckboxInput

from src.models.model_team import Team, TeamConfig, TeamMember
from src.models.model_user import User


class TeamAdmin(ModelView, model=Team):
    form_columns = [Team.name, Team.invite_code]
    name = "Team"
    name_plural = "Teams"

    column_list = [
        Team.id,
        Team.name,
        Team.invite_code,
    ]

    column_searchable_list = [
        Team.name,
        Team.invite_code,
    ]


class TeamMemberAdmin(ModelView, model=TeamMember):
    can_delete = False
    name = "Team Member"
    name_plural = "Team Members"

    column_list = [
        TeamMember.id,
        TeamMember.user,
        TeamMember.team,
        TeamMember.role,
    ]

    column_searchable_list = [
        TeamMember.role,
    ]

    column_filters = [
        ForeignKeyFilter(TeamMember.team_id, Team.name),
        ForeignKeyFilter(TeamMember.user_id, User.email),
    ]

    def column_format(self, model, name):
        if name == "user":
            return model.user.email
        if name == "team":
            return model.team.name


class SwitchWidget(CheckboxInput):
    def __call__(self, field, **kwargs):
        kwargs.update({"class": "form-check-input", "role": "switch"})
        checkbox = super().__call__(field, **kwargs)
        return Markup('<div class="form-check form-switch">') + checkbox + Markup("</div>")


class TeamConfigAdmin(ModelView, model=TeamConfig):
    name = "Team configurator"
    name_plural = "Team configurators"
    can_create = False
    can_delete = False

    column_list = [TeamConfig.id, TeamConfig.team_id, TeamConfig.name, TeamConfig.enabled]
    column_labels = {"team_id": "Team ID (empty = server)", "enabled": "Enabled"}
    form_columns = [TeamConfig.enabled]
    form_overrides = {"enabled": BooleanField}
    form_args = {"enabled": {"widget": SwitchWidget()}}

    def is_accessible(self, request):
        return bool(getattr(request.state, "is_global_admin", False))

    async def update_model(self, request, pk, data):
        # Never accept a change of scope or feature name from a form.
        return await super().update_model(request, pk, {"enabled": data["enabled"]})
