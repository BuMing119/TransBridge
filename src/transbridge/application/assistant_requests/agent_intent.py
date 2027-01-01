# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve user instructions against visible checks, independently of model-suggested identities."""

import re

from .models import RequestError, same_account

_ACTIONS = {
    "cancel": r"停掉|停止|取消|终止|别再查|别查|\b(?:stop|cancel)\b",
    "pause": r"暂停|先停一下|\bpause\b",
    "resume": r"继续|恢复|\b(?:continue|resume)\b",
    "recheck": r"重查|复查|再(?:次|重新)?(?:检查|查|核对)|重新(?:检查|核对|查)|\brecheck\b|\bcheck\b.*\bagain\b",
}
_CHANGES = re.compile(r"(?:改|换|扩大|缩小|增加|更改|调整).{0,6}(?:范围|目标|权限|选区)|改为|改成|整个工程|全部词条")
_UNSAFE = re.compile(
    r"不|没|无须|无需|勿|禁止|别(?:再)?(?:停|取消|暂停|继续|重查|检查)|例[如子]|假如|如果|引用|翻译这|"
    r"是什么意思|怎么|为何|为什么|是否|[?？]|(?:^|\s)(?:not|never|don't|example|if)\b",
    re.I,
)
_READ_ONLY = re.compile(
    r"依据|证据|记录|查看|显示|展示|哪几|原因|解释|举例|原文|译文|说明|刚才已|已经|说过|提到|了吗|了没|吗|呢|"
    r"\b(?:show|explain|why|evidence|quoted?|example|did|should|would)\b",
    re.I,
)
_TOPICS = ("术语", "语气", "称呼", "人名", "标点", "格式", "用词")
_SUPPLEMENT = re.compile(
    r"补充|背景|参考|语境|上下文|是|叫|指|称为|称作|代表|意味着|说话|应当|要|"
    r"\b(?:background|context|means|refers to|is|called)\b",
    re.I,
)
_NO_DELIVERY = re.compile(
    r"请检查|查看|依据|哪几|修改|[?？]|[吗呢]$|谢谢|多谢|再见|你好|辛苦了|"
    r"(?:不|别|禁止|没|勿|无需).{0,6}(?:补充|发|转|告诉|传|给|提供|分享|使用|参考|送)|"
    r"\b(?:thanks?|don't|never|not|why|which|how)\b",
    re.I,
)
_ADDRESSEE = re.compile(r"(?:发给|交给|告诉|只给|转给|补充给|send to)\s*([^:：，,。；;\n]+)", re.I)
_BOUNDARY = re.compile(r"[，,。；;\n]|并且?|同时|然后")


def validate_investigation(directive):
    proposed = directive["investigation"]
    if (
        not isinstance(proposed, dict)
        or set(proposed) != {"action", "run_id", "version"}
        or not isinstance(proposed["run_id"], str)
        or not proposed["run_id"]
        or type(proposed["version"]) is not int
        or proposed["action"] not in (*_ACTIONS, "supplement")
        or directive["action"] not in ("RESUME", "FOLLOW_UP")
        or (directive["action"] == "FOLLOW_UP" and proposed["action"] != "recheck")
        or (directive["action"] == "RESUME" and {"items", "goal", "constraints"}.intersection(directive))
    ):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "invalid investigation action")


def available_checks(requests, controls):
    superseded = {d.delegation.resumed_from for r in requests for d in r.dispatches if d.delegation}
    for request in requests:
        for dispatch in request.dispatches:
            grant = dispatch.delegation
            if not grant or dispatch.execution.request_revision != request.revision:
                continue
            control = controls.get(dispatch.run_id, {})
            if dispatch.status == "running" and not request.terminal and not control.get("cancelled"):
                actions = ["cancel", "resume" if control.get("paused") else "pause", "supplement"]
            elif dispatch.status in {"completed", "partial"} and grant.result_ref and dispatch.run_id not in superseded:
                actions = ["recheck"]
            else:
                continue
            yield request, dispatch, actions


def _matches(goal, text):
    # Never infer a unique target from row order or a provider-generated run ID.
    name = re.sub(r"检查|调查|核对|审查|选中|选区|台词|的", "", goal).strip()
    return bool(name and name.casefold() in text.casefold()) or any(word in goal and word in text for word in _TOPICS)


def _explicit(action, source, start, end):
    excerpt = source[start:end]
    # Check surrounding text too. A proposal may try to cut off a negation or opening quote.
    prefix = source[:start]
    if any(prefix.rfind(left) > prefix.rfind(right) for left, right in ("“”", "‘’", "「」", "『』")):
        return False
    if prefix.count('"') % 2 or prefix.count("`") % 2:
        return False
    if _BOUNDARY.split(source[:start])[-1].strip() and not _BOUNDARY.match(excerpt):
        return False
    if _BOUNDARY.split(source[end:])[0].strip() and _BOUNDARY.split(excerpt)[-1].strip():
        return False
    if _CHANGES.search(excerpt):
        return False
    actions = [key for key, pattern in _ACTIONS.items() if re.search(pattern, excerpt, re.I)]
    if action == "supplement":
        return not actions and bool(_SUPPLEMENT.search(excerpt)) and not _NO_DELIVERY.search(excerpt)
    if _UNSAFE.search(excerpt) or _READ_ONLY.search(excerpt):
        return False
    if re.search(r"""["'“”‘’「」『』`]""", excerpt):
        return False
    return actions == [action]


def parent_control_question(target, source, directive):
    """A proposal for a parent must not widen a named child control to its siblings."""
    action = directive["action"].lower()
    if (
        action not in {"pause", "resume", "cancel"}
        or not target
        or not any(
            d.delegation and d.status == "running" and d.execution.request_revision == target.revision
            for d in target.dispatches
        )
    ):
        return ""
    start, end = directive["span"]
    text = source.text[start:end]
    whole_parent = target.goal in text or re.search(r"全部|所有|整个|都|\ball\b", text, re.I)
    if action == "resume" and target.pause_reasons and text.strip() in {"继续", "恢复"}:
        whole_parent = True
    if whole_parent and _explicit(action, source.text, start, end):
        return ""
    return "请说明要操作哪项检查，还是要处理整个请求。"


def needs_check_reference(excerpts):
    """A regular batch must not bypass the single-use grant for an existing check."""
    return any(
        re.search(_ACTIONS["recheck"], text, re.I)
        or re.fullmatch(r"\s*(?:请)?(?:继续|恢复|continue|resume)[。！! ]*", text, re.I)
        or re.search(r"查看.{0,6}(?:依据|证据|原句|结果)|(?:依据|证据)是什么|哪几句", text)
        for text in excerpts
    )


def clarification(requests, controls, batch, source, directive, target):
    """Return a safe question when the proposed action cannot be uniquely verified."""
    proposed = directive["investigation"]
    action = proposed["action"]
    start, end = directive["span"]
    overlapping = any(
        other["message_id"] == source.message_id
        and other["local_id"] != directive["local_id"]
        and other["span"][0] < end
        and start < other["span"][1]
        for other in batch.proposal.directives
    )
    if overlapping or not _explicit(action, source.text, start, end):
        return "请说明要对哪项检查做什么，或在任务中心直接操作。"
    if action != "supplement" and any(
        other["local_id"] != directive["local_id"]
        and other.get("investigation", {}).get("run_id") == proposed["run_id"]
        and other["investigation"]["action"] != "supplement"
        for other in batch.proposal.directives
    ):
        return "同一项检查有多条操作要求，请说明要执行哪一项。"
    if action == "supplement":
        ended = [
            d
            for d in target.dispatches
            if d.delegation
            and d.run_id == proposed["run_id"]
            and d.execution.request_revision == target.revision
            and d.status != "running"
        ]
        if len(ended) == 1:
            return f"“{ended[0].delegation.goal}”已结束，没有收到这段补充内容。"
    if target.terminal != (directive["action"] == "FOLLOW_UP"):
        return "检查状态已变化，请重新说明要处理的检查。"
    scoped = [
        r
        for r in requests
        if r.scope == source.scope
        and r.session_id == batch.session_id
        and same_account(r.model_binding, batch.model_binding)
    ]
    checks = [(r, d) for r, d, actions in available_checks(scoped, controls) if action in actions]
    excerpt = source.text[start:end]
    addressed = _ADDRESSEE.search(excerpt) if action == "supplement" else None
    name = addressed.group(1) if addressed else excerpt
    matches = [(r, d) for r, d in checks if _matches(d.delegation.goal, name)]
    if action == "resume" and not matches and len(checks) == 1:
        rechecks = [d.delegation.goal for _, d, actions in available_checks(scoped, controls) if "recheck" in actions]
        if len(rechecks) == 1:
            return f"要恢复{checks[0][1].delegation.goal}，还是再检查一次{rechecks[0]}？"
    if len(matches) > 1:
        named = [(r, d) for r, d in matches if r.goal in excerpt]
        if named:
            matches = named
    if (
        not matches
        and len(checks) == 1
        and (
            (action == "supplement" and not addressed and not re.search(r"检查|术语补充|语气补充", excerpt))
            or re.fullmatch(r"(?:请|帮我)?(?:继续|恢复|暂停|停止|取消|重查|再检查一次)(?:检查)?[。！! ]*", excerpt)
        )
    ):
        matches = checks
    if len(matches) == 1:
        owner, dispatch = matches[0]
        if owner.request_id == target.request_id and (dispatch.run_id, dispatch.last_sequence) == (
            proposed["run_id"],
            proposed["version"],
        ):
            return ""
    names = [d.delegation.goal for _, d in checks]
    labels = [name if names.count(name) == 1 else f"{name}（{r.goal}）" for name, (r, _) in zip(names, checks)]
    if labels and len(set(labels)) == len(labels):
        return "请说明要处理哪项检查：" + "、".join(labels[:6]) + "。"
    return "无法区分这些检查，请补充检查范围或在任务中心选择。"
