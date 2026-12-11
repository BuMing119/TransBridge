# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Run one review stage, accepting completed batches on the calling thread."""

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed


def run_review_batches[Item, Output](
    batches: Iterable[list[Item]],
    worker: Callable[[list[Item]], Output],
    *,
    max_workers: int,
    stop_requested: Callable[[], bool],
    accept: Callable[[list[Item], Output], None],
    fail: Callable[[list[Item], Exception], None],
) -> None:
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(worker, batch): batch for batch in batches}
        for future in as_completed(futures):
            if stop_requested():
                for pending in futures:
                    pending.cancel()
                break
            if future.cancelled():
                continue
            batch = futures[future]
            try:
                accept(batch, future.result())
            except Exception as error:
                fail(batch, error)
