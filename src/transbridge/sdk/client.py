# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Assemble the public SDK for one explicitly identified launch."""

from dataclasses import dataclass
from typing import Self

from .context import Context, Events
from .entries import Entries
from .operations import History
from .protocol import WorkbenchError
from .references import Dialogue, Terminology
from .session import Session
from .tasks import Tasks
from .translation import Translation
from .workbench import Workbench


@dataclass(frozen=True, slots=True)
class Data:
    entries: Entries
    terminology: Terminology
    dialogue: Dialogue


@dataclass(frozen=True, slots=True)
class Operations:
    workbench: Workbench
    translation: Translation
    history: History
    tasks: Tasks


class Client:
    def __init__(self, session: Session):
        self._session = session
        try:
            self.info = session.call("hello", {})
        except BaseException:
            session.close()
            raise
        self.context = Context(session)
        self.events = Events(session)
        self.data = Data(Entries(session), Terminology(session), Dialogue(session))
        self.ops = Operations(Workbench(session), Translation(session), History(session), Tasks(session))

    def close(self) -> None:
        """Release this script's connection without revoking the user's grant."""
        self._session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


def open_client(launch_id: str) -> Client:
    from ._discovery import resolve
    from ._pipe import connect_pipe

    try:
        transport = connect_pipe(launch_id, resolve(launch_id))
    except FileNotFoundError:
        raise WorkbenchError("BINDING_EXPIRED", "找不到本次连接，请从原工作台重新打开 Codex。") from None
    except PermissionError:
        raise WorkbenchError("ACCESS_DENIED", "工作台授权已失效或客户端不允许访问。") from None
    except ValueError:
        raise WorkbenchError("INVALID_LAUNCH", "启动标识或连接信息无效，请从原工作台重新打开 Codex。") from None
    except OSError:
        raise WorkbenchError("UNAVAILABLE", "无法连接本机工作台，请检查客户端权限和窗口状态。") from None
    return Client(Session(launch_id, transport))
