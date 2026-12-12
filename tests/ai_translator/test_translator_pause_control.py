from __future__ import annotations

import threading

import pytest

from tests.ai_translator import test_prepared_names as support
from transbridge.ai_translator.translator.monitored_request import TranslationRequestStopped, monitored_chat
from transbridge.application.translation.ai_request_budget import AiRequestCancelledError
from transbridge.converter.translation_entry_collection import TranslationEntryCollection

make_translator = support.make_translator


def test_pause_allows_admitted_request_to_complete_and_gates_next_call():
    pause, stop, admitted, release = (threading.Event() for _ in range(4))
    pause.set()
    calls, results = [], []

    class Client:
        def chat(self, _messages, _tokens):
            calls.append("chat")
            admitted.set()
            assert release.wait(3)
            return "result"

        def cancel(self):
            calls.append("cancel")

    client = Client()
    first = threading.Thread(target=lambda: results.append(monitored_chat(client, [], 0, pause, stop)))
    first.start()
    assert admitted.wait(2)
    pause.clear()
    release.set()
    first.join(2)
    assert not first.is_alive()
    assert results == ["result"] and calls == ["chat"]

    admitted.clear()
    second = threading.Thread(target=lambda: results.append(monitored_chat(client, [], 0, pause, stop)))
    second.start()
    try:
        assert not admitted.wait(0.15)
        pause.set()
        assert admitted.wait(2)
    finally:
        pause.set()
        second.join(2)
    assert results == ["result", "result"]
    assert calls == ["chat", "chat"]


def test_stop_while_waiting_for_resume_does_not_send_a_request():
    pause, stop = threading.Event(), threading.Event()
    results = []

    class Client:
        def chat(self, *_):
            raise AssertionError("cancelled request reached the provider")

    client = Client()

    def call():
        try:
            monitored_chat(client, [], 0, pause, stop)
        except TranslationRequestStopped:
            results.append("cancelled")

    thread = threading.Thread(target=call)
    thread.start()
    stop.set()
    thread.join(2)
    assert not thread.is_alive()
    assert results == ["cancelled"]


def test_stop_during_term_retrieval_interrupts_batch_before_provider_admission(make_translator, monkeypatch):
    translator, provider, terms = make_translator(retrieval=True)
    active = support._entry()
    waiting = support._entry("later", original="Read this book", context="BOOK:DESC")
    collection = TranslationEntryCollection([active, waiting])
    stop = threading.Event()
    logs, threads = [], []
    match_terms = terms.match_terms_scoped

    def stop_during_retrieval(**kwargs):
        threads.append(threading.current_thread())
        stop.set()
        return match_terms(**kwargs)

    monkeypatch.setattr(terms, "match_terms_scoped", stop_during_retrieval)
    result = translator.translate(
        collection, None, lambda *_: None, stop, log_callback=lambda _idx, line: logs.append(line)
    )

    assert provider.translation_calls == []
    assert len(threads) == 1 and not threads[0].is_alive()
    budget = translator._request_budget.snapshot()
    assert budget.peak_preparing == 1 and budget.peak_in_flight == 0
    assert budget.preparing == budget.waiting_preparation == budget.waiting == budget.in_flight == 0
    assert result.failed_count == result.success_count == 0
    assert result.failed_entries == []
    assert result.entry_outcomes[active.identity].status == "cancelled"
    assert result.entry_outcomes[waiting.identity].status == "not_started"
    assert not any("模型请求失败" in line or "本批处理结束" in line for line in logs)


@pytest.mark.parametrize(
    ("stopping", "error"),
    [(True, RuntimeError("retrieval failed")), (False, AiRequestCancelledError("unrelated cancellation"))],
)
def test_retrieval_errors_need_both_request_cancellation_and_run_stop_to_interrupt(
    make_translator, monkeypatch, stopping, error
):
    translator, provider, terms = make_translator(retrieval=True)
    entry = support._entry()
    stop = threading.Event()

    def fail_retrieval(**_kwargs):
        if stopping:
            stop.set()
        raise error

    monkeypatch.setattr(terms, "match_terms_scoped", fail_retrieval)
    result = translator.translate(TranslationEntryCollection([entry]), None, lambda *_: None, stop)

    assert provider.translation_calls == []
    assert result.failed_count == 1
    assert result.entry_outcomes[entry.identity].status == "failed"
    assert str(error) in result.entry_outcomes[entry.identity].reason
