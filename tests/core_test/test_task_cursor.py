import unittest

from src.exceptions.exceptions import InvalidTaskCursorError, TaskCursorConflictError
from src.utils.task_cursor import decode_cursor, encode_cursor
from src.utils.task_position import MIN_RANK, MAX_RANK


class TestTaskCursor(unittest.TestCase):
    secret = "test signing key, not used in deployment"
    scope = {"team_id": 1, "stage_id": 2, "filters": {"only_my": True}, "executor_id": 10}

    def test_roundtrip_preserves_bigint(self):
        for rank in (MIN_RANK, -1, 0, MAX_RANK):
            cursor = encode_cursor(self.scope, 3, rank, 7, secret=self.secret)
            self.assertEqual(decode_cursor(cursor, self.scope, 3, secret=self.secret), (rank, 7))

    def test_generation_conflict(self):
        cursor = encode_cursor(self.scope, 3, 10, 7, secret=self.secret)
        with self.assertRaises(TaskCursorConflictError):
            decode_cursor(cursor, self.scope, 4, secret=self.secret)

    def test_wrong_team_stage_filters_or_user(self):
        cursor = encode_cursor(self.scope, 3, 10, 7, secret=self.secret)
        for change in ({"team_id": 2}, {"stage_id": 3}, {"filters": {}}, {"executor_id": 11}):
            with self.subTest(change=change), self.assertRaises(InvalidTaskCursorError):
                decode_cursor(cursor, {**self.scope, **change}, 3, secret=self.secret)

    def test_invalid_signature_encoding_or_secret(self):
        cursor = encode_cursor(self.scope, 3, 10, 7, secret=self.secret)
        changed = ("A" if cursor[0] != "A" else "B") + cursor[1:]
        for invalid in (changed, "!", "", cursor + "="):
            with self.subTest(invalid=invalid), self.assertRaises(InvalidTaskCursorError):
                decode_cursor(invalid, self.scope, 3, secret=self.secret)
        with self.assertRaises(InvalidTaskCursorError):
            decode_cursor(cursor, self.scope, 3, secret="different test key")
