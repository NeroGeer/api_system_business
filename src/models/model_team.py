from typing import TYPE_CHECKING, List

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Enum, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.models.model_base import Base
from src.scheme.schemas_team import TeamRole

if TYPE_CHECKING:
    from src.models.model_user import User


class Team(Base):
    """
    Database model representing a team.

    A team is a logical group of users that can collaborate on tasks,
    meetings, and other resources within the system.

    Attributes:
        id (int):
            Primary key identifier of the team.

        name (str):
            Unique team name.

        invite_code (str):
            Unique code used for joining the team.

        members (List[TeamMember]):
            List of users who are members of the team.
    """

    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)
    invite_code: Mapped[str] = mapped_column(
        String, unique=True, index=True, nullable=False
    )

    team_config: Mapped[list["TeamConfig"]] = relationship(
        back_populates="team",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )

    members: Mapped[List["TeamMember"]] = relationship(
        back_populates="team", lazy="selectin"
    )

    def __repr__(self):
        return f"Team name - ({self.name})"


class TeamMember(Base):
    """
    Association model representing a user membership in a team.

    This model implements a many-to-many relationship between users and teams,
    with an additional role field defining permissions inside the team.

    Attributes:
        id (int):
            Primary key identifier.

        user_id (int):
            Reference to the user.

        team_id (int):
            Reference to the team.

        role (TeamRole):
            Role of the user within the team (employee, manager).

        user (User):
            Relationship to the user entity.

        team (Team):
            Relationship to the team entity.
    """

    __tablename__ = "team_members"

    __table_args__ = (UniqueConstraint("user_id", "team_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))

    role: Mapped[TeamRole] = mapped_column(Enum(TeamRole), nullable=False)

    user: Mapped["User"] = relationship(
        back_populates="team_memberships", lazy="selectin"
    )
    team: Mapped["Team"] = relationship(back_populates="members", lazy="selectin")

    def __repr__(self):
        return f"Email user - {self.user.email}  Team name - ({self.team.name})"


class TeamConfig(Base):
    """NULL team_id identifies a server-wide feature switch."""

    __tablename__ = "team_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    enabled: Mapped[bool] = mapped_column(nullable=False)

    team: Mapped["Team"] = relationship(
        back_populates="team_config",
        lazy="raise",
    )

    __table_args__ = (
        UniqueConstraint("team_id", "name", name="uq_team_config_flag"),
        Index("uq_server_flag", "name", unique=True, postgresql_where=text("team_id IS NULL")),
    )


class TeamPermission(Base):
    """One role policy or one exception belonging to an active membership."""
    __tablename__ = "team_permissions"

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    user_id: Mapped[int | None]
    role: Mapped[str | None] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool]

    __table_args__ = (
        ForeignKeyConstraint(["user_id", "team_id"], ["team_members.user_id", "team_members.team_id"],
                             ondelete="CASCADE"),
        CheckConstraint("(user_id IS NULL) <> (role IS NULL)", name="permission_target"),
        CheckConstraint("role IN ('manager','employee')", name="permission_role"),
        CheckConstraint("name IN ('team.task.position.update','team.task.favorite.team.manage')",
                        name="team_permission_key"),
        UniqueConstraint("team_id", "role", "name", name="uq_team_role_permission"),
        UniqueConstraint("team_id", "user_id", "name", name="uq_team_user_permission"),
    )
