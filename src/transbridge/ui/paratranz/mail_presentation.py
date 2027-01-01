# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Render server-formatted mail with Qt's current foreground and no external resources."""

from html import escape
from html.parser import HTMLParser

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QTextDocumentFragment
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState


def _user_name(user_obj, fallback_id) -> str:
    """从嵌套的 user 对象中提取显示名，优先 nickname，次选 username。"""
    if isinstance(user_obj, dict) and user_obj:
        name = user_obj.get("nickname") or user_obj.get("username")
        if name:
            return str(name)
    return str(fallback_id)


def mail_contacts(mails, my_uid):
    # 以对方用户为维度聚合为对话列表
    seen: dict[int, dict] = {}
    for mail in mails:
        from_id = mail.get("from")
        to_id = mail.get("to")
        other_id = mail.get("uid", to_id if from_id == my_uid else from_id)
        if type(other_id) is not int or other_id <= 0:
            continue

        # 尝试从嵌套 user 对象取显示名
        if from_id == my_uid:
            other_user = mail.get("toUser") or mail.get("to_user") or {}
        else:
            other_user = mail.get("fromUser") or mail.get("from_user") or {}
        other_name = _user_name(mail.get("user") or other_user, other_id)

        if other_id not in seen:
            seen[other_id] = {"uid": other_id, "name": other_name, "last": mail}
        else:
            if mail.get("createdAt", "") > seen[other_id]["last"].get("createdAt", ""):
                seen[other_id]["last"] = mail
            # 用更好的名字覆盖（非纯数字）
            if other_name != str(other_id):
                seen[other_id]["name"] = other_name

    # 按最后消息时间降序排列（最新对话靠上）
    return sorted(
        seen.values(),
        key=lambda info: info["last"].get("createdAt", ""),
        reverse=True,
    )


class _MailMarkup(HTMLParser):
    # Keep paragraph structure and emphasis. Neither CSS nor server resource URLs
    # belong in a QLabel document with access to the recipient's filesystem.
    _tags = frozenset("p br b strong i em u s del ul ol li pre code blockquote sub sup".split())
    _hidden = frozenset(("style", "script", "head"))

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden_depth = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._hidden:
            self.hidden_depth += 1
        elif not self.hidden_depth and tag in self._tags:
            self.parts.append(f"<{tag}>")
        elif not self.hidden_depth and tag == "img":
            self.parts.append(escape(dict(attrs).get("alt") or ""))
        elif not self.hidden_depth and tag == "a":
            href = dict(attrs).get("href") or ""
            url = QUrl(href)
            if url.isValid() and url.scheme() in ("https", "http") and url.host():
                self.parts.append(f'<a href="{escape(href, quote=True)}">')
            else:
                self.parts.append("<a>")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._hidden:
            self.hidden_depth = max(0, self.hidden_depth - 1)
        elif not self.hidden_depth and (tag == "a" or tag in self._tags and tag != "br"):
            self.parts.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if not self.hidden_depth:
            self.parts.append(escape(data))


def mail_row(message: dict, *, outgoing: bool) -> QWidget:
    wrapper = QWidget()
    row = QHBoxLayout(wrapper)
    if outgoing:
        row.addStretch()
    row.addWidget(mail_bubble(message, outgoing=outgoing))
    if not outgoing:
        row.addStretch()
    return wrapper


def mail_bubble(message: dict, *, outgoing: bool) -> QLabel:
    created = str(message.get("createdAt") or "")[:16]
    bubble = QLabel()
    if source := message.get("html"):
        markup = _MailMarkup()
        markup.feed(str(source))
        markup.close()
        body = "".join(markup.parts)
        plain = QTextDocumentFragment.fromHtml(body).toPlainText()
        bubble.setTextFormat(Qt.TextFormat.RichText)
        bubble.setText(f"{body}<br><small>{escape(created)}</small>" if created else body)
    else:
        plain = str(message.get("content") or "")
        bubble.setTextFormat(Qt.TextFormat.PlainText)
        bubble.setText(f"{plain}\n{created}" if created else plain)
    bubble.setWordWrap(True)
    bubble.setMaximumWidth(450)
    flags = Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
    bubble.setTextInteractionFlags(flags | Qt.TextInteractionFlag.LinksAccessibleByMouse)
    bubble.setAccessibleName("我发送的私信" if outgoing else "收到的私信")
    bubble.setAccessibleDescription(f"{created}：{plain}" if created else plain)
    ComponentStyle.apply_static(bubble, ComponentKind.CARD)
    ComponentStyle.apply_state(bubble, SemanticState.INFO if outgoing else SemanticState.DEFAULT)
    return bubble
