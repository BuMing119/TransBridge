# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve a turn-local proposal against the user's words, before any job is reserved."""

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING
from uuid import uuid4

from .options import AgentOptionError

if TYPE_CHECKING:
    from transbridge.config.model_presets import ModelChoice

_UNAVAILABLE = "指定模型无法用于这项检查，请重新选择可用模型。"
_AMBIGUOUS = "无法确定这项检查要用的模型，请明确指定。"
_SELECT = re.compile(
    r"(?:交给|改用|换成|使用|指定|点名|选择|选用|(?<![费使利作应占启])用(?!量|途|户|词|法)|(?<![理自])由|让|"
    r"\busing\b|\buse\b|\bassign to\b)"
    r"\s*(?:模型|预设)?\s*[:：]?\s*[「“\"']?",
    re.I,
)
_SEPARATOR = re.compile(r"[,，、。;；\n]")
_SUFFIX = re.compile(
    r"""(?:$|[”」"'！!？?]|来|负责|帮我|再|检查|核对|分析|做|查|处理|完成|翻译|重查|进行|模型|预设|\b(?:to|for|on)\b)"""
)
_NEGATION = re.compile(r"不要|不用|不能|别|禁止|避免|排除|停用|不许|不再|不想|不让|不可|\b(?:not|never|avoid)\b|n't\b")
_PREFERENCE = re.compile(r"^(?:你|助手|合适|适合|低成本|更?便宜|更?省|最省|默认|当前|主模型|任意|可用)")


def _named_model(clause: str, names: tuple[str, ...]):
    """Only explicit instructions count. A purpose or a model name in isolation is not a command."""
    instructions = []
    for match in _SELECT.finditer(clause):
        tail = clause[match.end() :].strip()
        if not tail:
            continue
        name = next((name for name in names if tail.startswith(name.casefold())), None)
        if name:
            rest = tail[len(name.casefold()) :].lstrip()
            if not _SUFFIX.match(rest) or _NEGATION.search(clause):
                raise AgentOptionError(_AMBIGUOUS)
            instructions.append((name, clause[: match.start()] + rest))
            continue
        if _PREFERENCE.match(tail):
            continue
        # A missing or unapproved selection is never silently replaced. Ordinary material
        # references ("用术语表", "使用上下文") do not name a model.
        if not tail.startswith(("术语", "词典", "上下文", "原文", "选区", "翻译记忆", "工具", "技能", "附件", "选中")):
            instructions.append((None, clause[: match.start()]))
    if not instructions:
        for name in names:
            value = re.escape(name.casefold())
            if re.search(
                rf"(?:请\s*{value}|(?:模型|预设|[:：])\s*[「“]?{value}|"
                rf"{value}\s*(?:负责|检查|核对|重查|来查|模型|预设))",
                clause,
            ):
                if _NEGATION.search(clause):
                    raise AgentOptionError(_AMBIGUOUS)
                instructions.append((name, clause.replace(name.casefold(), "")))
    if len(instructions) > 1:
        raise AgentOptionError(_AMBIGUOUS)
    return instructions[0] if instructions else None


def _requested_name(source, goal, names):
    instructions = []
    for clause in _SEPARATOR.split(source.casefold()):
        if match := _named_model(clause, names):
            instructions.append(match)
    if not instructions:
        return ""
    requested = {name for name, _ in instructions}
    if len(requested) == 1:
        return requested.pop()
    # Keep task-specific associations independent of proposal order. Ignore common verbs.
    matched = set()
    for name, subject in instructions:
        subject = re.sub(r"检查|重查|核对|分析|模型|预设|请|再|负责|[「」“”\"']", " ", subject)
        if any(s in goal.casefold() for s in re.findall(r"(?=(\w\w))", subject)):
            matched.add(name)
    if len(matched) != 1:
        raise AgentOptionError(_AMBIGUOUS)
    return matched.pop()


@dataclass(frozen=True)
class ModelMenu:
    """A bounded-lifetime set of handles. Persist only the resolved binding on each dispatch."""

    entries: tuple[tuple[str, "ModelChoice"], ...]
    main_id: str
    main_name: str

    @classmethod
    def create(cls, choices, binding):
        return cls(
            tuple((uuid4().hex, choice) for choice in choices),
            binding.preset_id if binding else "",
            binding.name if binding else "",
        )

    def public(self):
        return {
            "main_model": self.main_name,
            "investigation_services": tuple(
                {"key": key, "name": item.name, "purpose": item.purpose} for key, item in self.entries
            ),
        }

    def select(self, key: str, *, source: str, goal: str, previous_id: str = "", known_names: tuple[str, ...] = ()):
        available = {choice.preset_id: choice for _, choice in self.entries}
        permitted = {c.name: c for c in available.values()}
        names = tuple(sorted(set(known_names).union(permitted), key=len, reverse=True))
        requested = _requested_name(source, goal, names)
        if requested is None or (requested and requested not in permitted):
            raise AgentOptionError(_UNAVAILABLE)
        if key:
            choice = dict(self.entries).get(key)
            if choice is None:
                raise AgentOptionError(_UNAVAILABLE)
        elif previous_id:
            choice = available.get(previous_id)
        elif requested:
            choice = permitted[requested]
        else:
            choice = available.get(self.main_id)
            if choice is None and len(available) == 1:
                choice = next(iter(available.values()))
        if choice is None:
            raise AgentOptionError(_UNAVAILABLE if previous_id or not available else _AMBIGUOUS)
        if requested and choice.name != requested:
            raise AgentOptionError("所选模型与指定模型不一致，请核对后再检查。")
        if previous_id and key and not requested:
            raise AgentOptionError("重新检查时更换模型需要用户明确指定。")
        return choice
