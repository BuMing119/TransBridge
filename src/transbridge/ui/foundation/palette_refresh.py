# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Support native application style changes and refresh existing widgets' QSS palette roles."""

from contextlib import contextmanager

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication, QWidget

_PREPARE_PALETTE = QEvent.Type(QEvent.registerEventType())


def palette_for_update(widget: QWidget) -> QPalette:
    """Resolve pending QSS roles before a theme subscriber overrides individual brushes."""
    if not widget.isVisible():
        QCoreApplication.sendEvent(widget, QEvent(_PREPARE_PALETTE))
    return widget.palette()


@contextmanager
def retain_style_windows(application: QApplication):
    # Native style propagation iterates widgets and may call Python event handlers.
    # A collection there must not destroy the last Python owner of a window mid-traversal.
    windows = application.topLevelWidgets()
    try:
        yield
    finally:
        windows.clear()


def _depth(widget: QWidget) -> int:
    if sip.isdeleted(widget):
        return -1
    depth = 0
    parent = widget.parentWidget()
    while parent is not None and not sip.isdeleted(parent):
        depth += 1
        parent = parent.parentWidget()
    return depth


def _refresh_widget(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    if sip.isdeleted(widget):
        return
    widget.style().polish(widget)
    if not sip.isdeleted(widget):
        widget.update()


class RefreshOnShow(QObject):
    """Resolve hidden pages against the latest palette just before they are shown."""

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._closed = False

    def close(self) -> None:
        # A replacement theme owner can show a page before DeferredDelete runs.
        self._closed = True
        self.deleteLater()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Show, _PREPARE_PALETTE) and isinstance(watched, QWidget):
            watched.removeEventFilter(self)
            if self._closed:
                return False
            _refresh_widget(watched)
            return sip.isdeleted(watched)
        return False


def refresh_palette_styles(application: QApplication, *, on_show: RefreshOnShow | None = None) -> None:
    style = application.style()
    style.unpolish(application)
    style.polish(application)
    # QSS also installs per-widget palettes used by item delegates and native
    # viewports. Restore and resolve these in parent order so inherited roles
    # follow the new application palette while explicit local roles survive.
    widgets = []
    for widget in application.allWidgets():
        if sip.isdeleted(widget) or not widget.testAttribute(Qt.WidgetAttribute.WA_WState_Polished):
            continue
        # Menus and other windows can be measured or rendered before show().
        # Reinstalling the same filter coalesces changes while a page is hidden.
        if on_show is not None and not widget.isVisible() and not widget.isWindow():
            widget.installEventFilter(on_show)
        else:
            widgets.append(widget)
    widgets.sort(key=_depth)
    # Palette-change handlers may remove a later sibling from this snapshot.
    for widget in widgets:
        if sip.isdeleted(widget):
            continue
        _refresh_widget(widget)
