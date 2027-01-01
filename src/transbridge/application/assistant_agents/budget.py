# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bounded accounting for a single investigation, including compatibility retries."""

from dataclasses import dataclass
import time


class LimitReached(RuntimeError):
    """Stop without repeating the last operation."""

    def __init__(self, message="", *, code=""):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class AgentLimits:
    rounds: int = 12
    queries: int = 40
    tokens: int = 40_000
    seconds: float = 300


class AgentBudget:
    def __init__(self, limits: AgentLimits, *, clock=time.monotonic):
        self._clock = clock
        self._deadline = clock() + limits.seconds
        self.rounds = limits.rounds
        self.queries = limits.queries
        self.remaining = limits.tokens
        self._reserved = {}
        self._settled = set()

    def check_time(self):
        if self._clock() >= self._deadline:
            raise LimitReached("调查已超时", code="AGENT_TIMEOUT")

    def begin_round(self):
        self.check_time()
        if self.rounds <= 0:
            raise LimitReached("已达到调查轮次上限")
        self.rounds -= 1

    def consume_queries(self, count: int):
        self.check_time()
        if self.queries < count:
            raise LimitReached("查询次数不足")
        self.queries -= count

    def reserve(self, attempt_id: str, tokens: int):
        self.check_time()
        if tokens <= 0 or tokens > self.remaining or attempt_id in self._reserved:
            raise LimitReached("模型调用额度不足或尝试重复")
        self.remaining -= tokens
        self._reserved[attempt_id] = tokens

    def settle(self, attempt_id: str, actual: int):
        if attempt_id not in self._reserved or actual < 0:
            raise ValueError("无效的模型用量记录")
        if attempt_id not in self._settled:
            self._settled.add(attempt_id)
            self.remaining += self._reserved[attempt_id] - actual
