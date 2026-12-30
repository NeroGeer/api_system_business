import unittest

from src.utils.task_position import MAX_RANK, MIN_RANK, RANK_STEP, rank_between


class TestTaskPositions(unittest.TestCase):
    def test_sparse_rank(self):
        self.assertEqual(rank_between(None, None), 0)
        self.assertEqual(rank_between(None, 0), -RANK_STEP)
        self.assertEqual(rank_between(0, None), RANK_STEP)
        self.assertEqual(rank_between(0, RANK_STEP), RANK_STEP // 2)
        self.assertEqual(rank_between(MIN_RANK, MAX_RANK), -1)

    def test_rebalance_required(self):
        for bounds in ((0, 0), (0, 1), (None, MIN_RANK), (MAX_RANK, None)):
            with self.subTest(bounds=bounds):
                self.assertIsNone(rank_between(*bounds))

    def test_repeated_insertion(self):
        right = RANK_STEP
        for _ in range(20):
            rank = rank_between(0, right)
            self.assertTrue(0 < rank < right)
            right = rank
        self.assertIsNone(rank_between(0, right))
