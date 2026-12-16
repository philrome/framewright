"""Colours, stylesheet and icons. Greys are neutral so they do not bias how footage looks."""
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

SURROUND = "#141414"  # around the picture
PANEL = "#1f1f1f"
CONTROL = "#303030"
EDGE = "#0e0e0e"
TEXT = "#dedede"
DIM = "#a2a2a2"
MARK = "#f2c230"  # china-marker yellow: playhead, focus, selection and the main button only
ALERT = "#e5705c"
KIND = {"video": "#6f9bc8", "audio": "#6fb58a", "image": "#b58cc4", "text": "#c9826b", "sequence": "#7f8ad6"}
NUMBERS = "Bahnschrift"  # or what stands in for it, see system.py; even-width digits keep timecode steady

STYLE = f"""
* {{ font-family: "Segoe UI"; font-size: 9pt; color: {TEXT}; }}
QMainWindow, QDialog, QMessageBox {{ background: {PANEL}; }}
QMainWindow::separator {{ background: {EDGE}; width: 6px; height: 6px; }}
QMainWindow::separator:hover {{ background: {MARK}; }}
QDockWidget {{ titlebar-close-icon: none; }}
QDockWidget::title {{ background: {PANEL}; padding: 7px 10px; border-bottom: 1px solid {EDGE}; }}
QDockWidget > QWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {PANEL}; border: none; }}
QMenuBar, QToolBar, QStatusBar {{ background: {PANEL}; border: none; }}
QToolBar {{ border-bottom: 1px solid {EDGE}; padding: 4px; spacing: 2px; }}
QStatusBar {{ border-top: 1px solid {EDGE}; }}
QStatusBar QLabel {{ color: {DIM}; }}
QMenuBar::item {{ padding: 5px 9px; background: transparent; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: #4a4a4a; }}
QMenu {{ background: {CONTROL}; border: 1px solid {EDGE}; padding: 4px; }}
QMenu::item {{ padding: 5px 24px 5px 12px; }}
QMenu::item:disabled {{ color: #7a7a7a; }}
QMenu::separator {{ height: 1px; background: #505050; margin: 4px 8px; }}
QToolButton, QPushButton {{ background: {CONTROL}; border: 1px solid transparent; border-radius: 5px; padding: 5px 12px; }}
QToolButton {{ background: transparent; padding: 5px 9px; }}
QToolButton:hover, QPushButton:hover {{ background: #4a4a4a; }}
QToolButton:checked {{ background: #555555; }}
QPushButton:checked {{ background: #555555; color: {MARK}; }}
QToolButton:pressed, QPushButton:pressed {{ background: #151515; }}
QToolButton:disabled, QPushButton:disabled {{ color: #777777; }}
QToolButton[tab="yes"] {{ padding: 5px 10px; color: {DIM}; }}
QToolButton[tab="yes"]:checked {{ background: {CONTROL}; color: {MARK}; }}
QToolButton[primary="yes"] {{ background: {MARK}; color: #000000; font-weight: 600; padding: 6px 22px; }}
QToolButton[primary="yes"]:hover {{ background: #ffd65a; }}
QToolButton[small="yes"] {{ padding: 2px; }}
QToolButton::menu-indicator {{ image: none; }}
QDoubleSpinBox, QSpinBox {{ padding: 2px 4px; }}
QTreeWidget {{ background: {PANEL}; border: none; outline: none; }}
QTreeWidget::item {{ padding: 4px 2px; }}
QTreeWidget::item:hover {{ background: #353535; }}
QTreeWidget::item:selected {{ background: #555555; color: {TEXT}; }}
QPushButton:default, QPushButton:focus, QToolButton:focus {{ border-color: {MARK}; }}
QLineEdit, QComboBox {{ background: #151515; border: 1px solid #474747; border-radius: 5px; padding: 4px 7px;
    selection-background-color: {MARK}; selection-color: #000000; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {MARK}; }}
QComboBox QAbstractItemView {{ background: {CONTROL}; border: 1px solid {EDGE}; selection-background-color: #555555; }}
QListWidget {{ background: {PANEL}; border: none; outline: none; }}
QListWidget::item {{ border: 2px solid transparent; border-radius: 5px; padding: 3px; }}
QListWidget::item:hover {{ background: #353535; }}
QListWidget::item:selected {{ border-color: {MARK}; background: #353535; color: {TEXT}; }}
QProgressBar {{ background: #151515; border: none; border-radius: 2px; max-height: 6px; }}
QProgressBar::chunk {{ background: {TEXT}; border-radius: 2px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid #777777; border-radius: 2px; background: #151515; }}
QCheckBox::indicator:checked {{ background: {MARK}; border-color: {MARK}; }}
QCheckBox:focus {{ color: {MARK}; }}
QSlider::groove:horizontal {{ height: 3px; background: #555555; border-radius: 1px; }}
QSlider::sub-page:horizontal {{ background: {DIM}; border-radius: 1px; }}
QSlider::handle:horizontal {{ width: 11px; height: 11px; margin: -4px 0; border-radius: 5px; background: {TEXT}; }}
QSlider::handle:horizontal:focus {{ background: {MARK}; }}
QScrollBar:vertical {{ background: {PANEL}; width: 11px; }}
QScrollBar:horizontal {{ background: {PANEL}; height: 11px; }}
QScrollBar::handle {{ background: #555555; border-radius: 5px; margin: 2px; min-height: 24px; min-width: 24px; }}
QAbstractScrollArea::corner {{ background: {PANEL}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; width: 0; }}
QToolTip {{ background: {CONTROL}; border: 1px solid {EDGE}; padding: 4px; }}
QLabel[role="dim"] {{ color: {DIM}; }}
QLabel[role="alert"] {{ color: {ALERT}; }}
QLabel[role="heading"] {{ font-size: 11pt; font-weight: 600; }}
QLabel[role="timecode"] {{ font-family: "{NUMBERS}"; font-size: 15pt; }}
QLabel[role="duration"] {{ font-family: "{NUMBERS}"; font-size: 11pt; color: {DIM}; }}
"""

_SHAPES = {
    "play": '<path d="M7 4l13 8-13 8z"/>',
    "sticker": '<path d="M5 3h14a2 2 0 012 2v9l-7 7H5a2 2 0 01-2-2V5a2 2 0 012-2zM14 19l5-5h-5zM8 8v2.500h2V8zM14 8v2.500h2V8zM7.500 13a5 5 0 004.500 3v-1.800A3.200 3.200 0 019.300 13z" fill-rule="evenodd"/>',
    "shop": '<path d="M3 5h18v14H3zM5 7v8l4-4 4 4 3-3 3 3V7z" fill-rule="evenodd"/><circle cx="18" cy="18" r="6" stroke="#1f1f1f" stroke-width="1.500"/><path d="M17 15h2v3h2l-3 3.500-3-3.500h2z" fill="#1f1f1f"/>',
    "mic": '<path d="M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0z"/><path d="M5 10h2v1a5 5 0 0 0 10 0v-1h2v1a7 7 0 0 1-6 6.9V21h3v2H8v-2h3v-3.1A7 7 0 0 1 5 11z"/>',
    "stop": '<path d="M5 5h14v14H5z"/>',
    "pause": '<path d="M6 4h4v16H6zM14 4h4v16h-4z"/>',
    "back": '<path d="M17 5v14L7 12z"/><path d="M4 5h2v14H4z"/>',
    "forward": '<path d="M7 5v14l10-7z"/><path d="M18 5h2v14h-2z"/>',
    "start": '<path d="M12 5v14l-8-7zM21 5v14l-8-7zM2 5h2v14H2z"/>',
    "end": '<path d="M12 5v14l8-7zM3 5v14l8-7zM20 5h2v14h-2z"/>',
    "sound": '<path d="M3 9v6h4l6 5V4L7 9z"/><path d="M16 8a5 5 0 010 8M18.500 5.500a9 9 0 010 13" fill="none" '
             'stroke-width="2"/>',
    "muted": '<path d="M3 9v6h4l6 5V4L7 9z"/><path d="M16 9l6 6M22 9l-6 6" fill="none" stroke-width="2"/>',
    "audio": '<path d="M9 4v11.200a3.500 3.500 0 102 3.100V8h7V4z"/>',
    "image": '<path d="M3 5h18v14H3zM5 7v8l4-4 4 4 3-3 3 3V7z" fill-rule="evenodd"/>',
    "video": '<path d="M3 5h18v14H3zM5 7v2h2V7zM5 11v2h2v-2zM5 15v2h2v-2zM17 7v2h2V7zM17 11v2h2v-2zM17 15v2h2v-2z" '
             'fill-rule="evenodd"/>',
    "eye": '<path d="M12 5C7 5 3 8.500 1.500 12 3 15.500 7 19 12 19s9-3.500 10.500-7C21 8.500 17 5 12 5zm0 11.500a4.500 '
           '4.500 0 110-9 4.500 4.500 0 010 9z" fill-rule="evenodd"/><circle cx="12" cy="12" r="2.500"/>',
    "hidden": '<path d="M4 3l17 17-1.500 1.500-17-17zM12 5c5 0 9 3.500 10.500 7-.6 1.400-1.600 2.800-3 4L8.500 5.500C9.600 5.200 10.800 5 '
              '12 5zM1.500 12c.7-1.600 2-3.300 3.700-4.600L15.800 18.500c-1.200.3-2.500.5-3.800.5-5 0-9-3.500-10.500-7z"/>',
    "solo": '<path d="M12 4a8 8 0 00-8 8v7h4v-7H6a6 6 0 0112 0h-2v7h4v-7a8 8 0 00-8-8z"/>',
    "locked": '<path d="M6 10V8a6 6 0 0112 0v2h2v11H4V10zm2.500 0h7V8a3.500 3.500 0 00-7 0z" fill-rule="evenodd"/>',
    "undo": '<path d="M9 4L3 9.500 9 15v-4h5a3.500 3.500 0 010 7H8v3h6a6.500 6.500 0 000-13H9z"/>',
    "redo": '<path d="M15 4l6 5.500-6 5.500v-4h-5a3.500 3.500 0 000 7h6v3h-6a6.500 6.500 0 010-13h5z"/>',
    "split": '<path d="M11 2h2v20h-2zM3 7h6v10H3zM15 7h6v10h-6z"/>',
    "crop": '<path d="M6 1h2v5h10v10h5v2h-5v5h-2v-5H6V8H1V6h5zM8 8v8h8V8z" fill-rule="evenodd"/>',
    "filter": '<circle cx="9" cy="9" r="6" opacity=".9"/><circle cx="15" cy="9" r="6" opacity=".55"/><circle cx="12" cy="15" r="6" opacity=".7"/>',
    "animate": '<circle cx="16" cy="12" r="6"/><path d="M1 8h6v2H1zM3 12h4v2H3zM1 16h7v2H1z"/>',
    "trash": '<path d="M9 3h6v2h5v2H4V5h5zM6 8h12l-1 13H7z"/>',
    "ripple": '<path d="M3 5h5v14H3zM22 5h-5v14h5zM15.500 8L10 12l5.500 4z"/>',
    "magnet": '<path d="M4 3h5v9a3 3 0 006 0V3h5v9a8 8 0 01-16 0zM4 6h5v2H4zM15 6h5v2h-5z" fill-rule="evenodd"/>',
    "marker": '<path d="M6 3h12v11l-6 7-6-7z"/>',
    "plus": '<path d="M11 5h2v6h6v2h-6v6h-2v-6H5v-2h6z"/>',
    "minus": '<path d="M5 11h14v2H5z"/>',
    "fit": '<path d="M2 5h2v14H2zM20 5h2v14h-2zM10 8v3h4V8l5 4-5 4v-3h-4v3l-5-4z"/>',
    "key": '<path d="M12 4l8 8-8 8-8-8z"/>',
    "key_off": '<path d="M12 4l8 8-8 8-8-8zM12 7.200L7.200 12l4.800 4.800 4.800-4.800z" fill-rule="evenodd"/>',
    "left": '<path d="M15 5v14l-8-7z"/>',
    "right": '<path d="M9 5v14l8-7z"/>',
    "up": '<path d="M5 15h14l-7-8z"/>',
    "down": '<path d="M5 9h14l-7 8z"/>',
    "pen": '<path d="M12 2l6 11-3.500 5h-5L6 13zM9 19.500h6V22H9z"/><circle cx="12" cy="12" r="1.800" fill="#1f1f1f"/>',
    "rect": '<path d="M3 5h18v14H3zM5 7v10h14V7z" fill-rule="evenodd"/>',
    "ellipse": '<path d="M12 4a10 8 0 100 16 10 8 0 000-16zM12 6a8 6 0 110 12 8 6 0 010-12z" fill-rule="evenodd"/>',
    "pick": '<path d="M14 6l1-1a2.800 2.800 0 014 4l-1 1 1 1-1.500 1.500-6-6L13 5zM11 9l4 4-7 7H4v-4z"/>',
    "effects": '<path d="M10 3l2.200 5.800L18 11l-5.800 2.200L10 19l-2.200-5.800L2 11l5.800-2.200zM18.500 14l1 2.500 2.500 1-2.500 1-1 2.500-1-2.500-2.500-1 2.500-1z"/>',
    "transition": '<path d="M2 5l9 7-9 7zM22 5l-9 7 9 7z"/>',
    "text": '<path d="M4 4h16v5h-2.500V6.500h-4V18h2.500v2.500H8V18h2.500V6.500h-4V9H4z"/>',
    "layers": '<path d="M12 3l10 5-10 5L2 8zM4.500 11L12 14.800 19.500 11l2.500 1.200-10 5-10-5zM4.500 15.200l7.500 3.800 7.500-3.800 2.500 1.200-10 5-10-5z"/>',
    "point": '<path d="M11 2h2v6h-2zM11 16h2v6h-2zM2 11h6v2H2zM16 11h6v2h-6z"/><circle cx="12" cy="12" r="2"/>',
    "object": '<path d="M3 3h6v2H5v4H3zM15 3h6v6h-2V5h-4zM3 15h2v4h4v2H3zM19 15h2v6h-6v-2h4z"/><circle cx="12" cy="12" r="4"/>',
    "planar": '<path d="M4 4l16 3v10L4 20zM6 6.500v11l12-2.300V8.600z" fill-rule="evenodd"/>',
    "bold": '<path d="M6 4h7a4.500 4.500 0 012.800 8A4.700 4.700 0 0113.500 20H6zM9 6.500v4h3.700a2 2 0 000-4zM9 13v4.500h4.200a2.200 2.200 0 000-4.500z" fill-rule="evenodd"/>',
    "italic": '<path d="M10 4h8v2.500h-2.800L11.500 17.500H14V20H6v-2.500h2.800l3.700-11H10z"/>',
    "align_left": '<path d="M3 5h18v2H3zM3 9.500h11v2H3zM3 14h18v2H3zM3 18.500h11v2H3z"/>',
    "align_center": '<path d="M3 5h18v2H3zM6.500 9.500h11v2h-11zM3 14h18v2H3zM6.500 18.500h11v2h-11z"/>',
    "align_right": '<path d="M3 5h18v2H3zM10 9.500h11v2H10zM3 14h18v2H3zM10 18.500h11v2H10z"/>',
    "app": '<path d="M2 3h20v18H2zM4 5v3h3V5zM4 16v3h3v-3zM17 5v3h3V5zM17 16v3h3v-3zM10 7v10l6-5z" '
           'fill-rule="evenodd"/>',
}


def pixmap(name: str, size: int, color: str = TEXT, ratio: float = 2.0) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="{color}" stroke="{color}" '
           f'stroke-width="0">{_SHAPES[name]}</svg>')
    result = QPixmap(round(size * ratio), round(size * ratio))
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size * ratio, size * ratio))
    painter.end()
    result.setDevicePixelRatio(ratio)
    return result


def dress(app):
    """Dark everywhere, also on a computer set to light colours: the stylesheet leaves some parts, such as tabs, to the system."""
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    if app.palette().window().color().lightness() > 127:  # Linux desktops that do not know about dark colours
        dark, role = QPalette(QColor(CONTROL), QColor(PANEL)), QPalette.ColorRole
        dark.setColor(role.Base, QColor("#151515"))
        dark.setColor(role.Highlight, QColor("#555555"))
        for part in (role.WindowText, role.Text, role.ButtonText):
            dark.setColor(QPalette.ColorGroup.Disabled, part, QColor("#777777"))
        app.setPalette(dark)
    app.setStyleSheet(STYLE)


@lru_cache(maxsize=None)  # the details panel is rebuilt on every selection, with hundreds of these
def icon(name: str, color: str = TEXT) -> QIcon:
    result = QIcon(pixmap(name, 20, color))
    result.addPixmap(pixmap(name, 20, QColor("#6a6a6a").name()), QIcon.Mode.Disabled)
    return result
