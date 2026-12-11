# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Styles for terminology navigation, workspace cards and filters."""


def compile_terminology_workbench_style(*, radius: int, radius_large: int, control_height: int) -> str:
    return f"""QFrame#terminologyWorkbenchSurface {{
    color: palette(text);
    background: palette(window);
    border: 0;
    border-radius: 0;
}}
QFrame#terminologyHeader {{
    background: palette(base);
    border: 0;
    border-bottom: 1px solid palette(mid);
}}
QFrame#terminologyWorkspaceCard {{
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: {radius_large}px;
}}
QFrame#terminologyOperationNotice {{
    color: palette(text);
    background: palette(base);
    border: 0;
    border-top: 1px solid palette(mid);
}}
QPushButton[tbTerminologyMenuButton="true"] {{
    padding-right: 22px;
}}
QPushButton[tbTerminologyMenuButton="true"]::menu-indicator {{
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: 6px;
}}
QLabel[tbTerminologyBrandTitle="true"] {{
    color: palette(text);
    font-size: 15pt;
    font-weight: 650;
}}
QLabel[tbTerminologyProjectTitle="true"] {{
    color: palette(text);
    font-size: 12pt;
    font-weight: 600;
}}
QFrame#terminologyTopNavigation {{
    background: transparent;
    border: 0;
}}
QToolButton[tbTerminologyCompactNav="true"] {{
    color: palette(text);
    background: transparent;
    border: 0;
    border-radius: {radius}px;
    min-height: 32px;
    padding: 0 12px;
    font-size: 10pt;
}}
QToolButton[tbTerminologyCompactNav="true"]:hover {{
    color: palette(link);
    background: palette(light);
}}
QToolButton[tbTerminologyCompactNav="true"]:checked {{
    color: palette(link);
    background: palette(light);
    font-weight: 600;
}}
QStackedWidget#terminologyObjectPages {{
    background: palette(window);
    border: 0;
}}
QLabel[tbTerminologyPageTitle="true"] {{
    color: palette(text);
    font-size: 22pt;
    font-weight: 650;
}}
QLabel[tbTerminologySectionTitle="true"] {{
    color: palette(text);
    font-size: 14pt;
    font-weight: 600;
}}
QLabel[tbTerminologyMetric="true"] {{
    color: palette(text);
    font-size: 20pt;
    font-weight: 650;
}}
QFrame[tbTerminologyCard="true"] {{
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: {radius_large}px;
}}
QFrame[tbTerminologySoftCard="true"] {{
    color: palette(text);
    background: palette(alternate-base);
    border: 1px solid palette(mid);
    border-radius: {radius_large}px;
}}
QFrame[tbTerminologyAlert="true"] {{
    color: palette(dark);
    background: palette(midlight);
    border: 1px solid palette(dark);
    border-radius: {radius_large}px;
}}
QFrame[tbTerminologyListRow="true"] {{
    background: transparent;
    border: 0;
    border-bottom: 1px solid palette(midlight);
}}
QPushButton[tbTerminologyFilter="true"] {{
    color: palette(shadow);
    background: transparent;
    border: 0;
    border-bottom: 2px solid transparent;
    border-radius: 0;
    min-height: {control_height}px;
    padding: 0 12px;
}}
QPushButton[tbTerminologyFilter="true"]:checked {{
    color: palette(link);
    border-bottom-color: palette(link);
    font-weight: 600;
}}"""
