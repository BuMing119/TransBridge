# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Render server-formatted mail with Qt's current foreground and no external resources."""

from html import escape
from html.parser import HTMLParser

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QTextDocumentFragment
from PyQt6.QtWidgets import QLabel

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState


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
