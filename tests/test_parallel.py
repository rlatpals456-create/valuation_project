import threading

import pytest

from parallel import map_concurrently


def test_map_concurrently_preserves_input_order():
    """Ranking depends on the order candidates arrive in, so results must line
    up with their inputs rather than with whichever call finished first."""
    def slower_when_earlier(n):
        threading.Event().wait(0.02 if n < 3 else 0)
        return n * 10

    assert map_concurrently(slower_when_earlier, [1, 2, 3, 4]) == [10, 20, 30, 40]


def test_map_concurrently_actually_runs_in_parallel():
    """Each call waits for every other to arrive. Run sequentially, the first
    would wait forever."""
    barrier = threading.Barrier(4, timeout=5)

    def wait_for_everyone(n):
        barrier.wait()
        return n

    assert map_concurrently(wait_for_everyone, [1, 2, 3, 4], workers=4) == [1, 2, 3, 4]


def test_map_concurrently_propagates_an_exception_from_a_worker():
    """Errors are the caller's to handle — the per-item warn-and-skip rules
    live at the call sites, so nothing may be swallowed here."""
    def explode(n):
        if n == 2:
            raise ValueError("boom")
        return n

    with pytest.raises(ValueError, match="boom"):
        map_concurrently(explode, [1, 2, 3])


def test_map_concurrently_handles_an_empty_input():
    assert map_concurrently(lambda n: n, []) == []
