import pytest

from transbridge.ui.tools.smart_assistant.request_priority import RequestPriority


@pytest.mark.parametrize("newer", [("a",), ("b", "c")])
def test_delayed_turn_cannot_consume_a_new_priority_even_for_the_same_request(newer):
    priority = RequestPriority()
    priority.replace(("a",))
    selecting = priority.snapshot
    priority.replace(iter(newer))
    priority.consume(selecting)
    assert priority.snapshot.request_ids == newer
    priority.consume(priority.snapshot)
    assert priority.snapshot.request_ids == ()
