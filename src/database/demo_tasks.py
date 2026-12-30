"""Generate coherent timelines in batches, without API requests or per-card SELECTs."""
from collections import defaultdict
from datetime import timedelta

from src.models.model_activity import Activity
from src.models.model_tasks import Task, TaskAttachment, TaskComment, TaskStageEvent, TaskWorkflowNote
from src.utils.task_position import RANK_STEP


ACTIONS = ("Проверить сценарий", "Описать требования", "Согласовать изменения",
           "Подготовить пример", "Уточнить ограничения", "Проверить расчёт",
           "Обновить документацию", "Собрать обратную связь")
NOTES = ("Собраны исходные данные", "Сверили требования с заказчиком",
         "Ждём ответ от смежной команды", "Получили пример для проверки",
         "Результат готов к обсуждению")
REASONS = ("Уточнить критерий приёмки", "Дополнить проверку граничных значений",
           "Сверить результат с новой спецификацией", "Повторить проверку на свежих данных")


def itinerary(position, last, number):
    # Every event corresponds to an actual edge on the board.
    route = list(range(position + 1))
    if position >= 2 and number % 11 == 0:
        route.remove(1)
    if position < last - 1 and number % 5 == 0:
        route += [position + 1, position] * (4 if number % 25 == 0 else 1)
    if position == last - 1 and number % 7 == 0:
        route += [last, position]
    return route


def task_row(project, team, members, stage, now, n):
    owner = members[1 + n % 4]
    closed = stage["type"] == "END"
    changed = now - timedelta(minutes=15 + (n * 71) % 43200)
    created = changed - timedelta(days=2 + n % 12)
    if stage["position"] == 0 and n % 5:
        created = changed = now - timedelta(hours=2 + n % 160)
    topic = project.topics[n % len(project.topics)]
    deadline = changed + timedelta(days=1 + (n % 9)) if closed else now + timedelta(hours=5 + n * 13 % 600 - 180)
    deadline = max(deadline, created + timedelta(hours=1))
    return dict(team_id=team, stage_id=stage["id"],
                title=f"{project.code.upper()}-{n:04d} · {ACTIONS[n % len(ACTIONS)]} — {topic}",
                description=f"Направление «{topic}». Сверить сценарий №{n} с требованиями, "
                            "зафиксировать результат и передать его команде.",
                executor_user_id=None if closed else owner, last_executor_user_id=owner if closed else None,
                created_at=created, change_stage_at=changed, deadline=deadline,
                grade=1 + n % 5 if closed else None, close_date=changed if closed else None)


def add_history(batch, task_id, row, manager, stages, route, n):
    owner = row["executor_user_id"] or row["last_executor_user_id"]
    start, end = row["created_at"], row["change_stage_at"]

    def audit(action, actor, when, **details):
        batch[Activity].append(dict(team_id=row["team_id"], task_id=task_id, author_id=actor,
                                    recipient_id=owner if actor == manager else manager,
                                    action=action, details=details, created_at=when))

    audit("task.created", manager, start, stage_id=stages[0]["id"])
    audit("task.executor", manager, start + timedelta(minutes=1), previous=None, current=owner)
    count = 5 if n % 8 == 0 else 1 + n % 3
    for i in range(count):
        batch[TaskWorkflowNote].append(dict(task_id=task_id, user_id=owner, kind="latest_comment",
            text=NOTES[i], created_at=start + timedelta(minutes=5 + i * 5)))
    if n % 3 != 0:
        messages = ((manager, "Уточни, пожалуйста, как будем проверять результат."),
                    (owner, "Сравню с контрольным примером и приложу итоги."),
                    (manager, "Хорошо. Отдельно проверь пустые значения."))
        for i, (user, message) in enumerate(messages[:2 + n % 2]):
            batch[TaskComment].append(dict(task_id=task_id, user_id=user, text=message,
                                           created_at=start + timedelta(minutes=30 + 5 * i)))
    if n % 4 == 0 or n % 13 == 0:
        for i in range(1 + int(n % 13 == 0)):
            content = (f"{row['title']}\n{row['description']}\n"
                       f"Материал {i + 1}. Демонстрационные данные.\n").encode()
            when = start + timedelta(minutes=45 + i)
            batch[TaskAttachment].append(dict(task_id=task_id, user_id=owner, created_at=when,
                name=f"Проверка-{n}-{i + 1}.txt", content=content))
            audit("task.attachment", owner, when, size=len(content))

    for step, (a, b) in enumerate(zip(route, route[1:]), 1):
        before, after = stages[a], stages[b]
        when = end - timedelta(hours=len(route) - 1 - step)
        privileged = "END" in (before["type"], after["type"])
        actor = manager if privileged or b < a else owner
        if b < a and before["type"] != "END":
            batch[TaskWorkflowNote].append(dict(task_id=task_id, user_id=actor, created_at=when,
                kind="return_reason", text=REASONS[(step // 2 + n) % len(REASONS)]))
        batch[TaskStageEvent].append(dict(task_id=task_id, payload={
            "from_stage_id": before["id"], "to_stage_id": after["id"],
            "from_stage": before, "to_stage": after, "user_id": actor, "changed_at": when.isoformat(),
        }))
        grade = (row["grade"] or 4) if after["type"] == "END" else None
        audit("task.stage", actor, when, previous=before["id"], current=after["id"], grade=grade)


async def seed_tasks(conn, project, team, members, stages, now):
    table = Task.__table__
    insert = table.insert().returning(table.c.id, sort_by_parameter_order=True)
    total = 0
    for stage, count in zip(stages, project.counts, strict=True):
        numbers = range(total + 1, total + count + 1)
        rows = [task_row(project, team, members, stage, now, n) for n in numbers]
        # Match the previous newest-first order, breaking timestamp ties by
        # insertion order (the generated primary keys will follow that order).
        for rank, i in enumerate(sorted(range(len(rows)), key=lambda i: (rows[i]["change_stage_at"], i), reverse=True), 1):
            rows[i]["relative_position"] = rank * RANK_STEP
        ids = (await conn.scalars(insert, rows)).all()
        batch = defaultdict(list)
        for task_id, row, n in zip(ids, rows, numbers, strict=True):
            route = itinerary(stage["position"], len(stages) - 1, n)
            add_history(batch, task_id, row, members[0], stages, route, n)
        for model, records in batch.items():
            await conn.execute(model.__table__.insert(), sorted(records, key=lambda x: x.get("created_at", now)))
        total += count
