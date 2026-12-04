"""Own terminology windows for each test in this package."""

import pytest


@pytest.fixture(autouse=True)
def own_terminology_windows(monkeypatch, own_window):
    from transbridge.ui.tools.terminology.window import TerminologyWindow

    # Closing a TerminologyWindow detaches it from the project but leaves its Qt tree alive.
    initialize = TerminologyWindow.__init__

    def initialize_owned(window, *args, **kwargs):
        initialize(window, *args, **kwargs)
        own_window(window)

    monkeypatch.setattr(TerminologyWindow, "__init__", initialize_owned)
