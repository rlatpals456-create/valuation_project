"""Runs the program's network fan-outs concurrently.

A single valuation makes hundreds of independent HTTP calls — a business
summary per candidate, a screen per region, statements per shortlisted peer —
and each was waiting for the previous one to come back. The work is pure I/O
latency, so threads are enough; nothing here is CPU-bound.

Workers are kept deliberately low. Yahoo Finance is an unofficial API that
already answers 429 under load, and a wider pool trades wall-clock time for a
higher chance of being throttled mid-run.
"""

from concurrent.futures import ThreadPoolExecutor

DEFAULT_WORKERS = 8


def map_concurrently(fn, items: list, workers: int = DEFAULT_WORKERS) -> list:
    """Applies `fn` to every item in parallel and returns the results in the
    order the items were given, not the order they finished — peer ranking
    reads that order.

    Exceptions raised inside `fn` propagate to the caller. Per-item
    warn-and-skip handling belongs at the call sites, which know what a
    failure means for that particular fetch.
    """
    items = list(items)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        return list(pool.map(fn, items))
