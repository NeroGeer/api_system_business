"""Signed keyset boundaries, independent of the continued existence of a card."""
import base64
import binascii
import hmac
import json

from src.exceptions.exceptions import InvalidTaskCursorError, TaskCursorConflictError
from src.utils.task_position import MIN_RANK, MAX_RANK


def _signature(payload: bytes, secret: str) -> bytes:
    return hmac.digest(secret.encode(), b"kanban-cursor-v1:" + payload, "sha256")


def encode_cursor(scope: dict, version: int, rank: int, task_id: int, *, secret: str, group=None) -> str:
    payload = json.dumps([scope, version, rank, task_id, group], separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(payload + _signature(payload, secret)).decode().rstrip("=")


def decode_cursor(cursor: str, scope: dict, version: int, *, secret: str) -> tuple[int, ...]:
    try:
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        if base64.urlsafe_b64encode(raw).decode().rstrip("=") != cursor:
            raise ValueError
        payload, signature = raw[:-32], raw[-32:]
        if not hmac.compare_digest(signature, _signature(payload, secret)):
            raise ValueError
        saved_scope, saved_version, rank, task_id, group = json.loads(payload)
        if (saved_scope != scope or type(saved_version) is not int
                or type(rank) is not int or not MIN_RANK <= rank <= MAX_RANK
                or type(task_id) is not int or task_id <= 0):
            raise ValueError
    except (ValueError, TypeError, binascii.Error) as exc:
        raise InvalidTaskCursorError() from exc
    if saved_version != version:
        raise TaskCursorConflictError()
    return (rank, task_id) if group is None else (group, rank, task_id)
