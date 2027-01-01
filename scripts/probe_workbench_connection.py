"""Probe a Windows workbench pipe using only a synthetic request and count.

Run with the project's Python for the two-process control. For a separate Codex
workspace test, run --serve, then run --launch ID in that workspace using the
same installation. The latter exercises Windows credential discovery too.
"""

import argparse
from contextlib import closing
import json
from pathlib import Path
import platform
import secrets
import subprocess
import sys
from threading import Event
import time

from transbridge.sdk._pipe import connect_pipe

_REQUEST = b'{"probe":true}'
_RESULT = b'{"count":3}'


def _client(launch_id: str, secret: bytes) -> None:
    with closing(connect_pipe(launch_id, secret)) as connection:
        if connection.exchange(_REQUEST, timeout=5) != _RESULT:
            raise RuntimeError("Unexpected probe response")
    print(_RESULT.decode("ascii"), flush=True)


def _probe(*, serve: bool) -> None:
    from transbridge.infra.workbench_ipc.pipe import PipeServer

    def handle(payload: bytes) -> bytes:
        if payload != _REQUEST:
            raise ValueError("Unexpected probe request")
        return _RESULT

    launch_id = secrets.token_hex(16)
    secret = secrets.token_bytes(32)
    disconnected = Event()
    server = PipeServer(launch_id, secret, handle, on_connect=disconnected.clear, on_disconnect=disconnected.set)
    server.start()
    try:
        if serve:
            from transbridge.infra.workbench_ipc.discovery import publish, revoke

            publish(launch_id, secret, time.time() + 120)
            try:
                print(f"Waiting up to 120s for --launch {launch_id}", flush=True)
                if not disconnected.wait(120):
                    raise TimeoutError("No authenticated probe connected")
            finally:
                revoke(launch_id)
        else:
            # The control passes its synthetic key via stdin, never argv or a file.
            subprocess.run(
                [sys.executable, "-I", str(Path(__file__).resolve()), "--control", launch_id],
                input=secret,
                check=True,
                timeout=15,
            )
    finally:
        start = time.monotonic()
        server.close()
        print(json.dumps({"shutdown_ms": round((time.monotonic() - start) * 1000, 2)}))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true", help="accept a separate client for 120 seconds")
    mode.add_argument("--launch", help="probe the specified synthetic launch")
    mode.add_argument("--control", help=argparse.SUPPRESS)
    args = parser.parse_args()
    print(
        json.dumps({"system": platform.system(), "version": platform.version(), "python": platform.python_version()}),
        flush=True,
    )
    try:
        if args.control:
            _client(args.control, sys.stdin.buffer.read(32))
        elif args.launch:
            from transbridge.sdk._discovery import resolve

            _client(args.launch, resolve(args.launch))
        else:
            _probe(serve=args.serve)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": type(exc).__name__, "winerror": getattr(exc, "winerror", None)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
