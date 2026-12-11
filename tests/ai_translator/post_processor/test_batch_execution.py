from threading import Event, Thread, get_ident

from transbridge.ai_translator.post_processor.batch_execution import run_review_batches


def test_batch_failures_are_reported_on_the_collector_thread_and_other_results_survive():
    collector = get_ident()
    accepted = []
    failures = []

    def worker(batch):
        assert get_ident() != collector
        if batch == [1]:
            raise RuntimeError("model error")
        return batch[0]

    def accept(batch, value):
        assert get_ident() == collector
        if value == 2:
            raise ValueError("invalid result")
        accepted.append((batch, value))

    def fail(batch, error):
        assert get_ident() == collector
        failures.append((batch[0], str(error)))

    run_review_batches([[1], [2], [3]], worker, max_workers=2, stop_requested=lambda: False, accept=accept, fail=fail)
    assert accepted == [([3], 3)]
    assert sorted(failures) == [(1, "model error"), (2, "invalid result")]


def test_stopping_discards_results_and_waits_for_in_flight_work():
    running = Event()
    stop_checked = Event()
    release = Event()
    events = []

    def worker(batch):
        if batch == [1]:
            assert running.wait(5)
        else:
            running.set()
            assert release.wait(5)

    def stop():
        stop_checked.set()
        return True

    runner = Thread(
        target=run_review_batches,
        args=([[1], [2]], worker),
        kwargs=dict(
            max_workers=2,
            stop_requested=stop,
            accept=lambda *args: events.append(args),
            fail=lambda *args: events.append(args),
        ),
    )
    runner.start()
    try:
        assert stop_checked.wait(5)
        assert runner.is_alive()
    finally:
        release.set()
        runner.join(5)
    assert not runner.is_alive()
    assert not events
