# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Input fields and tabular views using the current Qt palette."""


def compile_field_table_style(*, radius: int, control_height: int, small_size: float) -> str:
    return f"""
QLineEdit[tbComponentKind="input"], QComboBox[tbComponentKind="input"],
QSpinBox[tbComponentKind="input"], QDoubleSpinBox[tbComponentKind="input"] {{
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: {radius}px;
    min-height: {control_height - 2}px;
    padding: 0 10px;
    selection-background-color: palette(highlight);
    selection-color: palette(highlighted-text);
}}
QLineEdit[tbComponentKind="input"]:focus, QComboBox[tbComponentKind="input"]:focus,
QSpinBox[tbComponentKind="input"]:focus, QDoubleSpinBox[tbComponentKind="input"]:focus {{
    border: 1px solid palette(link);
}}
QPlainTextEdit[tbComponentKind="input"] {{
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: {radius}px;
    padding: 4px 6px;
    selection-background-color: palette(highlight);
    selection-color: palette(highlighted-text);
}}
QPlainTextEdit[tbComponentKind="input"]:focus {{
    border: 1px solid palette(link);
}}
QLineEdit[tbComponentKind="input"][tbReadOnlyField="true"],
QTextEdit[tbComponentKind="input"][tbReadOnlyField="true"],
QPlainTextEdit[tbComponentKind="input"][tbReadOnlyField="true"] {{
    color: palette(text);
    background: palette(midlight);
}}

QTableView[tbComponentKind="table"],
QTreeView[tbComponentKind="table"] {{
    color: palette(text);
    background: palette(base);
    alternate-background-color: palette(alternate-base);
    border: 0;
    border-radius: 0;
    gridline-color: palette(mid);
    selection-background-color: palette(highlight);
    selection-color: palette(highlighted-text);
    outline: 0;
}}
QTableView[tbComponentKind="table"]::item,
QTreeView[tbComponentKind="table"]::item {{
    border: 0;
    border-bottom: 1px solid palette(midlight);
    padding: 3px 8px;
}}
QTableView[tbComponentKind="table"]::item:selected,
QTreeView[tbComponentKind="table"]::item:selected {{
    color: palette(highlighted-text);
    background: palette(highlight);
}}
QTableView[tbComponentKind="table"] QHeaderView::section,
QTreeView[tbComponentKind="table"] QHeaderView::section {{
    color: palette(shadow);
    background: palette(midlight);
    border: 0;
    border-right: 1px solid palette(mid);
    border-bottom: 1px solid palette(mid);
    padding: 7px 8px;
    font-size: {small_size:g}pt;
    font-weight: 600;
}}
""".strip()
