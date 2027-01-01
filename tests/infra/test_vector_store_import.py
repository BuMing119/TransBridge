"""Ordinary desktop imports must not initialize the native vector backend."""

import subprocess
import sys
from textwrap import dedent

import numpy as np


def test_operation_ui_does_not_load_faiss():
    # Other tests may already have initialized FAISS in the pytest interpreter.
    script = dedent("""
        import sys
        from transbridge.ui.operations.production import build_operation_plan_facade

        assert "transbridge.infra.vector_store" not in sys.modules
        assert "faiss" not in sys.modules
    """)
    subprocess.run([sys.executable, "-c", script], check=True, timeout=30)


def test_explicit_vector_store_export_still_supports_search():
    from transbridge.infra import VectorStore
    from transbridge.infra.vector_store import VectorStore as Implementation

    assert VectorStore is Implementation
    store = VectorStore(dimension=2)
    store.add(np.eye(2, dtype=np.float32), ["first", "second"])
    assert store.search(np.array([0, 1], dtype=np.float32), top_k=1) == [("second", 1.0)]
