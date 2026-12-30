"""Sparse signed BIGINT ranks. None means a rebalance is needed."""

RANK_STEP = 1 << 20
MIN_RANK = -(1 << 63)
MAX_RANK = (1 << 63) - 1


def rank_between(left: int | None, right: int | None) -> int | None:
    if left is None and right is None:
        return 0
    if left is None:
        return right - RANK_STEP if right >= MIN_RANK + RANK_STEP else None
    if right is None:
        return left + RANK_STEP if left <= MAX_RANK - RANK_STEP else None
    return left + (right - left) // 2 if right - left > 1 else None
