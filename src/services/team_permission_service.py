


class TeamPermissionService:
    def __init__(self, repo, context):
        self.repo = repo
        self.ctx = context
        self.team_id = context.scope.team_id

