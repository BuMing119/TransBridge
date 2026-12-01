# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Start-page creation controls in the application-wide theme."""

START_CREATION_STYLE = """
QLabel#startCreationHeading {
    font-weight: bold;
    color: palette(shadow);
}
QPushButton#startCreationChoice, QPushButton#startPluginDropTarget {
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: 14px;
    padding: 0;
}
QPushButton#startPluginDropTarget {
    border: 2px dashed palette(mid);
    background: palette(window);
}
QPushButton#startCreationChoice:enabled:hover, QPushButton#startPluginDropTarget:enabled:hover {
    background: palette(light);
    border-color: palette(link);
}
QPushButton#startCreationChoice:enabled:focus, QPushButton#startPluginDropTarget:enabled:focus {
    border-color: palette(link);
}
QPushButton#startCreationChoice:pressed, QPushButton#startPluginDropTarget:pressed {
    background: palette(highlight);
}
QLabel#startCreationIcon, QLabel#startDropIcon {
    background: palette(light);
    border-radius: 10px;
}
QLabel#startDropIcon {
    background: palette(base);
    border: 1px solid palette(mid);
}
QLabel#startCreationTitle { font-weight: bold; }
QLabel#startCreationDetail, QLabel#startCreationTipText { color: palette(shadow); }
QFrame#startCreationTip {
    background: palette(midlight);
    border: 1px solid palette(mid);
    border-radius: 12px;
}
"""
