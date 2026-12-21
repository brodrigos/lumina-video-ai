"""Dark visual theme for Lumina Video AI (Fusion style + QSS)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette

ACCENT = "#8b5cf6"
ACCENT_CYAN = "#22d3ee"

STYLESHEET = """
* { outline: none; }
QWidget { color: #e5e7eb; font-size: 10pt; }
QMainWindow { background-color: #0a0e17; }
QFrame#header { background-color: #0e1422; border-bottom: 1px solid #1c2740; }
QLabel#appTitle { font-size: 15pt; font-weight: 700; color: #f8fafc; }
QLabel#versionChip { background-color: #1a2238; color: #93c5fd; border: 1px solid #2a3a5e;
    border-radius: 9px; padding: 2px 9px; font-size: 8.5pt; font-weight: 600; }
QScrollArea#sidebar { background: transparent; border: none; }
QWidget#sidebarContent { background-color: #0b1020; }
QFrame#card { background-color: #101728; border: 1px solid #1d2942; border-radius: 12px; }
QLabel#cardTitle { color: #8fa3c4; font-size: 8.5pt; font-weight: 700; }
QLabel#muted { color: #8b9bb8; font-size: 9pt; }
QLabel#hint { color: #7b8bab; font-size: 8.5pt; }
QLabel#accent { color: #7dd3fc; font-weight: 600; }
QLabel#fileName { color: #f1f5f9; font-weight: 600; font-size: 10pt; }
QLabel#fieldLabel { color: #a7b6d0; font-size: 9pt; }
QComboBox, QSpinBox, QLineEdit { background-color: #0b1222; border: 1px solid #24324f;
    border-radius: 7px; padding: 5px 9px; color: #e5e7eb; min-height: 20px; }
QComboBox:hover { border-color: #3b4d75; }
QComboBox:focus { border-color: #8b5cf6; }
QComboBox:disabled { color: #5b6a86; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView { background-color: #111a2e; border: 1px solid #2a3a5e;
    selection-background-color: #6d28d9; selection-color: white; padding: 4px; }
QPushButton { background-color: #1a2338; border: 1px solid #2b3a5c; border-radius: 8px;
    padding: 7px 14px; color: #e2e8f0; font-weight: 600; }
QPushButton:hover { background-color: #22304d; border-color: #3d5280; }
QPushButton:pressed { background-color: #16203a; }
QPushButton:disabled { color: #5b6a86; background-color: #121a2c; border-color: #1c2740; }
QPushButton#primary { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #0ea5e9);
    border: none; color: white; padding: 9px 20px; font-weight: 700; }
QPushButton#primary:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8b5cf6, stop:1 #22d3ee); }
QPushButton#primary:disabled { background: #1a2338; color: #5b6a86; }
QPushButton#accentBtn { background-color: #2a1e5c; border: 1px solid #7c3aed; color: #ede9fe; }
QPushButton#accentBtn:hover { background-color: #35257a; border-color: #a78bfa; }
QPushButton#accentBtn:disabled { background-color: #171a2c; border-color: #262a44; color: #5b6a86; }
QPushButton#flat { background: transparent; border: none; color: #93c5fd; padding: 6px 10px; font-weight: 600; }
QPushButton#flat:hover { background-color: #16203a; border-radius: 8px; }
QPushButton#flat:disabled { color: #4b5a76; }
QPushButton#playButton { background-color: #e9edf7; color: #0b1222; border: none; border-radius: 19px;
    min-width: 38px; max-width: 38px; min-height: 38px; max-height: 38px; padding: 0; }
QPushButton#playButton:hover { background-color: #ffffff; }
QPushButton#playButton:disabled { background-color: #1c2740; }
QCheckBox { spacing: 8px; color: #cbd5e1; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px; border: 1px solid #33456b;
    background-color: #0b1222; }
QCheckBox::indicator:hover { border-color: #8b5cf6; }
QCheckBox::indicator:checked { background-color: #7c3aed; border-color: #a78bfa;
    image: url({assets}/check.png); }
QCheckBox::indicator:checked:hover { background-color: #8b5cf6; }
QSlider::groove:horizontal { height: 5px; background: #1c2740; border-radius: 2px; }
QSlider::sub-page:horizontal { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #22d3ee);
    border-radius: 2px; }
QSlider::handle:horizontal { width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
    background: #f8fafc; border: 2px solid #8b5cf6; }
QSlider#previewSlider::groove:horizontal { height: 8px; background: #1c2740; border-radius: 4px; }
QSlider#previewSlider::sub-page:horizontal { height: 8px; border-radius: 4px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #22d3ee); }
QSlider#previewSlider::handle:horizontal { width: 22px; height: 22px; margin: -8px 0; border-radius: 11px;
    background: #f8fafc; border: 3px solid #8b5cf6; }
QSlider#previewSlider::handle:horizontal:hover { border-color: #a78bfa; }
QSlider#previewSlider:disabled::handle:horizontal { background: #334155; border-color: #1c2740; }
QFrame#videoPane { background-color: #060913; border: 1px solid #1b2640; border-radius: 12px; }
QLabel#paneChip { background-color: #131c31; color: #a5b4cf; border: 1px solid #24324f;
    border-radius: 8px; padding: 3px 10px; font-size: 8pt; font-weight: 700; }
QLabel#paneChipAccent { background-color: #241a52; color: #d8b4fe; border: 1px solid #6d28d9;
    border-radius: 8px; padding: 3px 10px; font-size: 8pt; font-weight: 700; }
QLabel#paneInfo { color: #7f90ad; font-size: 8.5pt; }
QLabel#overlayTitle { color: #dbe4f5; font-size: 12pt; font-weight: 600; }
QLabel#overlaySub { color: #8496b5; font-size: 9.5pt; }
QFrame#timelinePanel { background-color: #0e1422; border-top: 1px solid #1c2740; }
QTabWidget#mainTabs::pane { border: none; background: transparent; }
QTabWidget#mainTabs::tab-bar { alignment: left; }
QTabWidget#mainTabs QTabBar::tab { background: transparent; color: #8fa3c4; padding: 8px 14px;
    margin: 6px 2px 0 10px; border: none; border-bottom: 2px solid transparent;
    font-size: 9pt; font-weight: 600; }
QTabWidget#mainTabs QTabBar::tab:hover { color: #cbd5e1; }
QTabWidget#mainTabs QTabBar::tab:selected { color: #f1f5f9; border-bottom: 2px solid #8b5cf6; }
QTabWidget#mainTabs QTabBar#mainTabBar[queueRunning="true"]::tab:last { color: #ede9fe;
    background-color: #1b1740; border-bottom: 2px solid #22d3ee;
    border-top-left-radius: 7px; border-top-right-radius: 7px; }
QTabWidget#mainTabs QTabBar#mainTabBar[queueRunning="true"]::tab:last:hover { color: #ffffff; }
QTabWidget#mainTabs QTabBar#mainTabBar[queueRunning="true"]::tab:last:selected { color: #ffffff;
    background-color: #241a52; border-bottom: 2px solid #22d3ee; }
QWidget#editorTab, QWidget#queueTab { background: transparent; }
QWidget#queueList { background: transparent; }
QFrame#queueRow { background-color: #101728; border: 1px solid #1d2942; border-radius: 9px; }
QLabel#queueName { color: #f1f5f9; font-weight: 600; font-size: 9.5pt; }
QLabel#queueStatus { font-size: 8.5pt; }
QPushButton#queueBtn { background-color: #1a2338; border: 1px solid #2b3a5c; border-radius: 6px;
    padding: 4px 10px; font-size: 8.5pt; font-weight: 600; min-height: 14px; }
QPushButton#queueBtn:hover { background-color: #22304d; border-color: #3d5280; }
QPushButton#queueBtn:disabled { color: #5b6a86; background-color: #121a2c; border-color: #1c2740; }
QPushButton#queueBtnDanger { background-color: #2a1620; border: 1px solid #5c2a3c; border-radius: 6px;
    padding: 4px 10px; color: #fda4af; font-size: 8.5pt; font-weight: 600; min-height: 14px; }
QPushButton#queueBtnDanger:hover { background-color: #3a1d2b; border-color: #9f1239; color: #fecdd3; }
QPushButton#queueBtnDanger:disabled { color: #5b6a86; background-color: #121a2c; border-color: #1c2740; }
QLabel#timeLabel { color: #cbd5e1; font-family: "DejaVu Sans Mono", "Noto Sans Mono", monospace;
    font-size: 9.5pt; font-weight: 600; }
QProgressBar { background-color: #16203a; border: none; border-radius: 4px; max-height: 8px;
    min-height: 8px; text-align: center; color: transparent; }
QWidget#queueTab QProgressBar { max-height: 6px; min-height: 6px; }
QScrollArea { background: transparent; }
QProgressBar::chunk { border-radius: 4px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #22d3ee); }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #2a3a5e; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QToolTip { background-color: #111a2e; color: #e5e7eb; border: 1px solid #33456b; padding: 5px; }
QMessageBox, QDialog { background-color: #0e1422; }
QMenu { background-color: #111a2e; border: 1px solid #2a3a5e; padding: 5px; }
QMenu::item { padding: 6px 18px; border-radius: 6px; }
QMenu::item:selected { background-color: #35257a; }
"""


def build_palette() -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor("#0a0e17"))
    pal.setColor(QPalette.WindowText, QColor("#e5e7eb"))
    pal.setColor(QPalette.Base, QColor("#0b1222"))
    pal.setColor(QPalette.AlternateBase, QColor("#111a2e"))
    pal.setColor(QPalette.Text, QColor("#e5e7eb"))
    pal.setColor(QPalette.Button, QColor("#1a2338"))
    pal.setColor(QPalette.ButtonText, QColor("#e2e8f0"))
    pal.setColor(QPalette.Highlight, QColor("#7c3aed"))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ToolTipBase, QColor("#111a2e"))
    pal.setColor(QPalette.ToolTipText, QColor("#e5e7eb"))
    pal.setColor(QPalette.PlaceholderText, QColor("#64748b"))
    pal.setColor(QPalette.Link, QColor("#7dd3fc"))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#5b6a86"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#5b6a86"))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor("#5b6a86"))
    return pal


def _assets_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)
    candidates = []
    if base:
        candidates.append(Path(base) / "assets")
    app_dir = os.environ.get("LUMINA_APPIMAGE_DIR")
    if app_dir:
        candidates.append(Path(app_dir) / "usr" / "share" / "lumina" / "assets")
    candidates.append(Path(__file__).resolve().parent.parent / "assets")
    for cand in candidates:
        if cand.is_dir():
            return cand.as_posix()
    return candidates[-1].as_posix()


def apply_theme(app) -> None:
    app.setStyle("Fusion")
    app.setPalette(build_palette())
    app.setFont(QFont("Noto Sans", 10))
    app.setStyleSheet(STYLESHEET.replace("{assets}", _assets_dir()))
