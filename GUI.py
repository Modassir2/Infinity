import html as _html
import math
import os
import re
import sys
import tempfile
import threading
import time

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAbstractTextDocumentLayout,
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QRadialGradient,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtMultimedia import QAudioInput, QMediaCaptureSession, QMediaDevices, QMediaFormat, QMediaRecorder
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollBar,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from markdown_it import MarkdownIt

try:
    from pygments import highlight as _pyg_highlight
    from pygments.formatters import HtmlFormatter
    from pygments.lexers import get_lexer_by_name
except Exception:  # pragma: no cover - pygments ships with rich, but be safe
    _pyg_highlight = None

import main as backend
from main import execute_tools, generate, history, run_command, utils


# ======================================================================================
#  THEME
# ======================================================================================
MONO = "'Cascadia Mono','Consolas','Menlo',monospace"
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")


def _qc(hexstr, alpha=255):
    c = QColor(hexstr)
    c.setAlpha(alpha)
    return c


def _scaled(c, k):
    c2 = QColor(c)
    c2.setAlpha(max(0, min(255, int(c.alpha() * k))))
    return c2


class Palette:
    def __init__(self, dark):
        self.dark = dark
        if dark:
            self.bg_a, self.bg_b = _qc("#0B1030"), _qc("#1C1046")
            self.blobs = [("#3D6BFF", 0.60), ("#9B4DFF", 0.55), ("#00D4B4", 0.34), ("#FF4F9A", 0.38)]
            self.glass_top, self.glass_bot = QColor(255, 255, 255, 46), QColor(255, 255, 255, 14)
            self.smoke = QColor(8, 10, 32, 70)
            self.rim_hi, self.rim_lo, self.rim_hi2 = QColor(255, 255, 255, 190), QColor(255, 255, 255, 26), QColor(255, 255, 255, 90)
            self.sheen, self.glow = 46, 22
            self.text_c, self.dim_c = _qc("#F2F4FF"), _qc("#9EA8D4")
            self.link = "#8FB4FF"
            self.accent = _qc("#6C8CFF")
            self.user_a, self.user_b = QColor(80, 125, 255, 175), QColor(145, 90, 255, 160)
            self.sel_c = QColor(110, 150, 255, 120)
            self.code_bg, self.inline_code = "rgba(0,0,24,38%)", "rgba(255,255,255,14%)"
            self.pyg_style = "monokai"
        else:
            self.bg_a, self.bg_b = _qc("#DCE8FF"), _qc("#F1E4FF")
            self.blobs = [("#5B8DFF", 0.55), ("#C07CFF", 0.45), ("#40E0C8", 0.40), ("#FF8FBF", 0.45)]
            self.glass_top, self.glass_bot = QColor(255, 255, 255, 178), QColor(255, 255, 255, 80)
            self.smoke = QColor(255, 255, 255, 0)
            self.rim_hi, self.rim_lo, self.rim_hi2 = QColor(255, 255, 255, 255), QColor(120, 135, 190, 55), QColor(255, 255, 255, 200)
            self.sheen, self.glow = 90, 50
            self.text_c, self.dim_c = _qc("#1A2042"), _qc("#5A6591")
            self.link = "#2457E6"
            self.accent = _qc("#4F73F5")
            self.user_a, self.user_b = QColor(70, 110, 245, 228), QColor(130, 86, 240, 218)
            self.sel_c = QColor(80, 120, 255, 95)
            self.code_bg, self.inline_code = "rgba(30,40,100,10%)", "rgba(30,40,100,12%)"
            self.pyg_style = "friendly"


P = Palette(True)
THEME_VER = 0


def set_theme(dark):
    global P, THEME_VER
    P = Palette(dark)
    THEME_VER += 1
    app = QApplication.instance()
    if app:
        app.setStyleSheet(app_qss())


def system_is_dark():
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        return True


def app_qss():
    d = P.dark
    bg = "#1A1F3F" if d else "#F4F6FF"
    fg = "#F2F4FF" if d else "#1A2042"
    bd = "rgba(255,255,255,45)" if d else "rgba(60,80,160,55)"
    handle = "rgba(190,200,255,90)" if d else "rgba(70,90,180,115)"
    return f"""
    QToolTip {{ background:{bg}; color:{fg}; border:1px solid {bd}; padding:4px 8px; }}
    QMenu {{ background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:10px; padding:5px; }}
    QMenu::item {{ padding:6px 22px; border-radius:6px; }}
    QMenu::item:selected {{ background:rgba(108,140,255,115); }}
    QMenu::item:disabled {{ color:rgba(150,150,170,150); }}
    QScrollBar:vertical {{ background:transparent; width:8px; margin:2px 1px; }}
    QScrollBar::handle:vertical {{ background:{handle}; border-radius:3px; min-height:28px; }}
    QScrollBar::handle:vertical:hover {{ background:rgba(200,210,255,160); }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0px; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
    """


# ======================================================================================
#  GLASS PAINTING PRIMITIVES
# ======================================================================================
def paint_backdrop(p, rect, t):
    """Deep gradient with slowly drifting colour blobs - what the glass sits on."""
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0.0, P.bg_a)
    g.setColorAt(1.0, P.bg_b)
    p.fillRect(rect, QBrush(g))
    w, h = rect.width(), rect.height()
    radius = max(w, h) * 0.62
    for i, (col, alpha) in enumerate(P.blobs):
        ph = t * (0.20 + 0.06 * i) + i * 1.7
        cx = rect.left() + w * (0.5 + 0.40 * math.cos(ph * 1.10 + i))
        cy = rect.top() + h * (0.5 + 0.40 * math.sin(ph * 0.90 + i * 2.0))
        rg = QRadialGradient(QPointF(cx, cy), radius)
        c0, c1 = QColor(col), QColor(col)
        c0.setAlphaF(alpha)
        c1.setAlphaF(0.0)
        rg.setColorAt(0.0, c0)
        rg.setColorAt(1.0, c1)
        p.fillRect(rect, QBrush(rg))


def glass_rim(p, rect, radius, width=1.2):
    rim = QLinearGradient(rect.topLeft(), rect.bottomRight())
    rim.setColorAt(0.00, P.rim_hi)
    rim.setColorAt(0.35, P.rim_lo)
    rim.setColorAt(0.65, P.rim_lo)
    rim.setColorAt(1.00, P.rim_hi2)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QBrush(rim), width))
    inner = rect.adjusted(width / 2, width / 2, -width / 2, -width / 2)
    p.drawRoundedRect(inner, radius - width / 2, radius - width / 2)


def glass_panel(p, rect, radius, tint=None, strength=1.0, smoke=True):
    """A single pane of 'liquid glass': smoke, gradient body, specular sheen, caustic glow, rim light."""
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    if smoke and P.smoke.alpha():
        p.fillPath(path, P.smoke)
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0.0, _scaled(P.glass_top, strength))
    g.setColorAt(1.0, _scaled(P.glass_bot, strength))
    p.fillPath(path, QBrush(g))
    if tint is not None:
        p.fillPath(path, tint if isinstance(tint, QBrush) else QBrush(tint))
    p.setClipPath(path)
    top_h = rect.height() * 0.6
    sh = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + top_h))
    sh.setColorAt(0.0, QColor(255, 255, 255, int(P.sheen * strength)))
    sh.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.fillRect(QRectF(rect.left(), rect.top(), rect.width(), top_h), QBrush(sh))
    bot_h = rect.height() * 0.30
    bg = QLinearGradient(QPointF(rect.left(), rect.bottom()), QPointF(rect.left(), rect.bottom() - bot_h))
    bg.setColorAt(0.0, QColor(255, 255, 255, int(P.glow * strength)))
    bg.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.fillRect(QRectF(rect.left(), rect.bottom() - bot_h, rect.width(), bot_h), QBrush(bg))
    p.setClipping(False)
    glass_rim(p, rect, radius)
    p.restore()


def paint_orb(p, c, r, t=0.0, glyph=True):
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = r * (1.0 + 0.025 * math.sin(t * 2.0))
    glow = QRadialGradient(c, r * 2.4)
    a = P.accent
    glow.setColorAt(0.0, QColor(a.red(), a.green(), a.blue(), 95))
    glow.setColorAt(1.0, QColor(a.red(), a.green(), a.blue(), 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(glow))
    p.drawEllipse(c, r * 2.4, r * 2.4)
    body = QRadialGradient(QPointF(c.x() - r * 0.35, c.y() - r * 0.40), r * 1.55)
    body.setColorAt(0.0, QColor("#D5E3FF"))
    body.setColorAt(0.45, QColor("#6C8CFF"))
    body.setColorAt(1.0, QColor("#7A3FE0"))
    p.setBrush(QBrush(body))
    p.drawEllipse(c, r, r)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 170), 1.0))
    p.drawEllipse(c, r - 0.5, r - 0.5)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 140))
    p.drawEllipse(QPointF(c.x() - r * 0.33, c.y() - r * 0.50), r * 0.34, r * 0.18)
    if glyph:
        f = QFont()
        f.setPointSizeF(max(6.0, r * 0.95))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 235))
        p.drawText(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, "\u221e")
    p.restore()


def draw_icon(p, kind, r, col):
    c = r.center()
    k = min(r.width(), r.height()) * 0.21
    pen = QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    P_ = QPointF
    if kind == "close":
        p.drawLine(c + P_(-k, -k), c + P_(k, k))
        p.drawLine(c + P_(-k, k), c + P_(k, -k))
    elif kind == "min":
        p.drawLine(c + P_(-k, k * 0.5), c + P_(k, k * 0.5))
    elif kind == "plus":
        p.drawLine(c + P_(-k, 0), c + P_(k, 0))
        p.drawLine(c + P_(0, -k), c + P_(0, k))
    elif kind == "send":
        p.drawLine(c + P_(0, k), c + P_(0, -k))
        p.drawLine(c + P_(-k * 0.85, -k * 0.15), c + P_(0, -k))
        p.drawLine(c + P_(k * 0.85, -k * 0.15), c + P_(0, -k))
    elif kind == "mic":
        p.drawRoundedRect(QRectF(c.x() - k * 0.4, c.y() - k * 1.15, k * 0.8, k * 1.45), k * 0.4, k * 0.4)
        p.drawArc(QRectF(c.x() - k * 0.9, c.y() - k * 0.55, k * 1.8, k * 1.75), 180 * 16, 180 * 16)
        p.drawLine(c + P_(0, k * 1.2), c + P_(0, k * 1.7))
        p.drawLine(c + P_(-k * 0.5, k * 1.7), c + P_(k * 0.5, k * 1.7))
    elif kind == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(c.x() - k * 0.7, c.y() - k * 0.7, k * 1.4, k * 1.4), 1.5, 1.5)
    elif kind == "theme":
        p.drawEllipse(c, k, k)
        path = QPainterPath()
        path.moveTo(c.x(), c.y() - k)
        path.arcTo(QRectF(c.x() - k, c.y() - k, 2 * k, 2 * k), 90, 180)
        path.closeSubpath()
        p.setBrush(col)
        p.drawPath(path)
    elif kind == "settings":
        p.drawEllipse(c, k * 0.42, k * 0.42)
        p.save()
        p.translate(c)
        for angle in (0, 45, 90, 135):
            p.save()
            p.rotate(angle)
            p.drawRoundedRect(QRectF(-k * 0.12, -k, k * 0.24, k * 0.55), k * 0.08, k * 0.08)
            p.restore()
        p.restore()
    elif kind == "pin":
        p.save()
        p.translate(c)
        p.rotate(35)
        p.drawRoundedRect(QRectF(-k * 0.5, -k * 1.1, k, k * 1.1), 2, 2)
        p.drawLine(P_(-k * 0.9, k * 0.05), P_(k * 0.9, k * 0.05))
        p.drawLine(P_(0, k * 0.05), P_(0, k * 1.15))
        p.restore()
    elif kind == "drop":
        path = QPainterPath()
        path.moveTo(c.x(), c.y() - k * 1.15)
        path.cubicTo(c.x() + k * 1.2, c.y() + k * 0.05, c.x() + k * 0.85, c.y() + k * 1.15, c.x(), c.y() + k * 1.15)
        path.cubicTo(c.x() - k * 0.85, c.y() + k * 1.15, c.x() - k * 1.2, c.y() + k * 0.05, c.x(), c.y() - k * 1.15)
        p.drawPath(path)


# ======================================================================================
#  MARKDOWN  ->  Qt rich text
# ======================================================================================
def _highlight(code, lang, _attrs):
    esc = _html.escape(code)
    if not (lang and _pyg_highlight):
        return esc
    try:
        lexer = get_lexer_by_name(lang)
        fmt = HtmlFormatter(nowrap=True, noclasses=True, style=P.pyg_style)
        return _pyg_highlight(code, lexer, fmt)
    except Exception:
        return esc


_md = MarkdownIt("commonmark", {"breaks": True, "html": False, "highlight": _highlight}).enable(
    ["table", "strikethrough"]
)
_CODE_RE = re.compile(r'<pre><code(?: class="[^"]*")?>(.*?)</code></pre>', re.S)


def md_to_html(text):
    out = _md.render(text)

    def code_block(m):
        body = m.group(1).rstrip("\n")
        return (
            '<table width="100%" cellspacing="0" cellpadding="9" style="margin-top:4px;margin-bottom:6px;">'
            f'<tr><td style="background-color:{P.code_bg};">'
            f'<pre style="margin:0;white-space:pre-wrap;font-family:{MONO};font-size:9.5pt;">{body}</pre>'
            "</td></tr></table>"
        )

    out = _CODE_RE.sub(code_block, out)
    return out.replace("<table>", '<table cellspacing="0" cellpadding="5" border="0">')


def doc_css():
    return f"""
    a {{ color:{P.link}; }}
    h1 {{ font-size:15pt; margin-top:6px; margin-bottom:4px; }}
    h2 {{ font-size:13.5pt; margin-top:6px; margin-bottom:4px; }}
    h3 {{ font-size:12pt; margin-top:4px; margin-bottom:3px; }}
    p {{ margin-top:0px; margin-bottom:6px; }}
    ul, ol {{ margin-top:2px; margin-bottom:6px; }}
    li {{ margin-bottom:2px; }}
    code {{ font-family:{MONO}; font-size:9.5pt; background-color:{P.inline_code}; }}
    th {{ font-weight:bold; }}
    """


# ======================================================================================
#  HELPERS FOR HISTORY / TEXT
# ======================================================================================
def _short(s, n=160):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1] + "\u2026"


def content_text(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    parts, images = [], 0
    for item in content:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            if item.get("type") in ("text", "input_text", "output_text"):
                parts.append(item.get("text", ""))
            elif item.get("type") in ("image_url", "input_image"):
                images += 1
    text = "\n".join(x for x in parts if x).strip()
    if images:
        tag = "\U0001f5bc  Image attached" if images == 1 else f"\U0001f5bc  {images} images attached"
        text = tag + ("\n" + text if text else "")
    return text


def history_to_items(hist):
    items = []
    for m in hist:
        role = (m.get("role") or "").lower()
        if role == "user":
            t = content_text(m.get("content"))
            if t:
                items.append(("user", t))
        elif role == "assistant":
            t = content_text(m.get("content"))
            if t:
                items.append(("assistant", t))
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function", {})
                items.append(("tool", f"{fn.get('name', '?')}({_short(fn.get('arguments', ''))})"))
        if m.get("type") == "function_call":
            items.append(("tool", f"{m.get('name', '?')}({_short(m.get('arguments', ''))})"))
    return items


def _norm_cmd(s):
    head, sep, rest = s.partition(" ")
    return head.lower() + sep + rest


# ======================================================================================
#  SMALL WIDGETS
# ======================================================================================
class GlassButton(QAbstractButton):
    def __init__(self, kind, size=28, tooltip="", checkable=False, accent=False, parent=None):
        super().__init__(parent)
        self.kind, self.accent = kind, accent
        self._hover = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setCheckable(checkable)

    def set_kind(self, kind, tooltip=None):
        self.kind = kind
        if tooltip is not None:
            self.setToolTip(tooltip)
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        tint = None
        enabled = self.isEnabled()
        if self.accent and enabled:
            lg = QLinearGradient(r.topLeft(), r.bottomRight())
            lg.setColorAt(0, P.user_a)
            lg.setColorAt(1, P.user_b)
            tint = QBrush(lg)
        elif self.isChecked():
            tint = QColor(P.accent.red(), P.accent.green(), P.accent.blue(), 120)
        elif self._hover and enabled:
            tint = QColor(255, 255, 255, 48 if P.dark else 120)
        if self.isDown() and enabled:
            r = r.adjusted(1, 1, -1, -1)
        glass_panel(p, r, r.height() / 2, tint=tint, strength=0.9 if enabled else 0.5)
        col = QColor("#FFFFFF") if (self.accent and enabled) else QColor(P.text_c)
        if not enabled:
            col.setAlpha(110)
        draw_icon(p, self.kind, r, col)


class StatusLine(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self.text, self.color, self.busy, self._t = "Ready", QColor("#34D399"), False, 0.0

    def set_state(self, text, color, busy, t=None):
        self.text, self.color, self.busy = text, QColor(color), busy
        if t is not None:
            self._t = t
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = self.height() / 2
        pulse = 0.5 + 0.5 * math.sin(self._t * 6.0) if self.busy else 0.0
        cx, rad = 16.0, 3.6 + pulse * 0.9
        glow = QRadialGradient(QPointF(cx, cy), 11)
        gc = QColor(self.color)
        gc.setAlpha(int(110 + 60 * pulse))
        gc2 = QColor(self.color)
        gc2.setAlpha(0)
        glow.setColorAt(0, gc)
        glow.setColorAt(1, gc2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), 11, 11)
        p.setBrush(self.color)
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        f = QFont(self.font())
        f.setPointSizeF(9.2)
        p.setFont(f)
        p.setPen(P.dim_c)
        p.drawText(QRectF(32, 0, self.width() - 40, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)


class AttachChip(QWidget):
    removed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(30)
        self.text = ""
        self.btn = GlassButton("close", 22, "Remove attached images", parent=self)
        self.btn.clicked.connect(self.removed.emit)
        self.hide()

    def set_count(self, n):
        if n <= 0:
            self.hide()
            return
        self.text = "\U0001f5bc  1 image attached" if n == 1 else f"\U0001f5bc  {n} images attached"
        w = QFontMetrics(self.font()).horizontalAdvance(self.text)
        self.setFixedWidth(w + 62)
        self.show()
        self.update()

    def resizeEvent(self, e):
        self.btn.move(self.width() - 26, (self.height() - 22) // 2)

    def paintEvent(self, e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        glass_panel(p, r, r.height() / 2, strength=0.9)
        p.setPen(P.text_c)
        p.drawText(QRectF(14, 0, self.width() - 40, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)


class InputEdit(QTextEdit):
    submit = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.document().setDocumentMargin(3)
        self.setPlaceholderText("Message Infinity\u2026  (type /help for commands)")
        self.viewport().setAutoFillBackground(False)
        self.setFixedHeight(28)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def _fit(self, size):
        self.setFixedHeight(int(min(max(size.height() + 4, 28), 120)))

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submit.emit()
            return
        super().keyPressEvent(e)

    def insertFromMimeData(self, source):
        self.insertPlainText(source.text())

    def scrollContentsBy(self, dx, dy):
        # keep the translucent viewport from smearing the glass while it scrolls
        self.viewport().update()

    def restyle(self):
        self.setStyleSheet(
            f"QTextEdit {{ background: transparent; border: none; color: {P.text_c.name()};"
            f" selection-background-color: rgba(108,140,255,130); }}"
        )
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.PlaceholderText, P.dim_c)
        self.setPalette(pal)


class InputBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.attach = GlassButton("plus", 32, "Attach image(s)")
        self.edit = InputEdit()
        self.voice = GlassButton("mic", 32, "Start voice input", checkable=True)
        self.send = GlassButton("send", 36, "Send", accent=True)
        lay.addWidget(self.attach, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addWidget(self.edit, 1, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.voice, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addWidget(self.send, 0, Qt.AlignmentFlag.AlignBottom)
        self.edit.restyle()

    def paintEvent(self, e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        glass_panel(p, r, min(24.0, r.height() / 2))


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(520)
        self.setModal(True)

        self.original = utils.load_config()
        form = QFormLayout()
        form.setContentsMargins(18, 18, 18, 10)
        form.setSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.base_url = QLineEdit(str(self.original.get("base_url", "")))
        self.api_key = QLineEdit(str(self.original.get("api_key", "")))
        self.model_id = QLineEdit(str(self.original.get("model_id", "")))
        self.chrome_path = QLineEdit(str(self.original.get("chrome_path", "")))

        self.context_length = QSpinBox()
        self.context_length.setRange(1, 10_000_000)
        self.context_length.setValue(int(self.original.get("context_length", 8192)))
        self.buffer_token = QSpinBox()
        self.buffer_token.setRange(0, 10_000_000)
        self.buffer_token.setValue(int(self.original.get("buffer_token", 2048)))
        self.primary_monitor = QSpinBox()
        self.primary_monitor.setRange(1, 64)
        self.primary_monitor.setValue(int(self.original.get("primary_monitor", 1)))
        self.keep_images = QSpinBox()
        self.keep_images.setRange(0, 10000)
        self.keep_images.setValue(int(self.original.get("keep_images", 999)))
        self.n_retry = QSpinBox()
        self.n_retry.setRange(0, 1000)
        self.n_retry.setValue(int(self.original.get("n_retry", 3)))
        self.max_characters = QSpinBox()
        self.max_characters.setRange(1, 100_000_000)
        self.max_characters.setValue(int(self.original.get("max_characters", 10000)))
        self.screen_x = QSpinBox()
        self.screen_x.setRange(1, 100000)
        resolution = self.original.get("screen_resolution", {}) or {}
        self.screen_x.setValue(int(resolution.get("x", 1920)))
        self.screen_y = QSpinBox()
        self.screen_y.setRange(1, 100000)
        self.screen_y.setValue(int(resolution.get("y", 1080)))

        form.addRow("Base URL", self.base_url)
        form.addRow("API Key", self.api_key)
        form.addRow("Model ID", self.model_id)
        form.addRow("Context Length", self.context_length)
        form.addRow("Buffer Token", self.buffer_token)
        form.addRow("Primary Monitor", self.primary_monitor)

        resolution_row = QWidget()
        resolution_layout = QHBoxLayout(resolution_row)
        resolution_layout.setContentsMargins(0, 0, 0, 0)
        resolution_layout.setSpacing(8)
        resolution_layout.addWidget(QLabel("Width"))
        resolution_layout.addWidget(self.screen_x)
        resolution_layout.addWidget(QLabel("Height"))
        resolution_layout.addWidget(self.screen_y)
        form.addRow("Screen Resolution", resolution_row)

        form.addRow("Keep Images", self.keep_images)
        form.addRow("Retry Count", self.n_retry)
        form.addRow("Max Characters", self.max_characters)

        chrome_row = QWidget()
        chrome_layout = QHBoxLayout(chrome_row)
        chrome_layout.setContentsMargins(0, 0, 0, 0)
        chrome_layout.setSpacing(6)
        chrome_layout.addWidget(self.chrome_path)
        browse = QPushButton("Browse...")
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.clicked.connect(self._browse_chrome)
        chrome_layout.addWidget(browse)
        form.addRow("Chrome Path", chrome_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Apply).setText("Apply")
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self._apply)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _browse_chrome(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Chrome Executable",
            "",
            "Executable (*.exe);;All files (*)",
        )
        if path:
            self.chrome_path.setText(path)

    def _apply(self):
        updated = dict(self.original)
        updated.update({
            "base_url": self.base_url.text().strip(),
            "context_length": self.context_length.value(),
            "buffer_token": self.buffer_token.value(),
            "api_key": self.api_key.text().strip(),
            "model_id": self.model_id.text().strip(),
            "primary_monitor": self.primary_monitor.value(),
            "screen_resolution": {
                "x": self.screen_x.value(),
                "y": self.screen_y.value(),
            },
            "keep_images": self.keep_images.value(),
            "n_retry": self.n_retry.value(),
            "max_characters": self.max_characters.value(),
            "chrome_path": self.chrome_path.text().strip(),
        })

        if not updated["base_url"]:
            QMessageBox.warning(self, "Invalid Settings", "Base URL cannot be empty.")
            return
        if not updated["api_key"]:
            QMessageBox.warning(self, "Invalid Settings", "API Key cannot be empty.")
            return
        if not updated["model_id"]:
            QMessageBox.warning(self, "Invalid Settings", "Model ID cannot be empty.")
            return

        try:
            utils.save_config(updated)
        except Exception as err:
            QMessageBox.critical(self, "Settings Save Failed", f"Could not save config.json:\n{err}")
            return

        try:
            backend.config.update_config()
        except Exception as err:
            QMessageBox.critical(
                self,
                "Settings Saved, Update Failed",
                f"config.json was saved, but the live configuration could not be applied:\n{err}",
            )
            return

        self.accept()


class TitleBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        self._t = 0.0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 9, 0)
        lay.setSpacing(6)
        lay.addStretch(1)
        self.btn_new = GlassButton("plus", 28, "New chat")
        self.btn_theme = GlassButton("theme", 28, "Toggle light / dark glass")
        self.btn_settings = GlassButton("settings", 28, "Settings")
        self.btn_pin = GlassButton("pin", 28, "Always on top", checkable=True)
        self.btn_opacity = GlassButton("drop", 28, "Window opacity: 100%")
        self.btn_min = GlassButton("min", 28, "Minimize")
        self.btn_close = GlassButton("close", 28, "Close")
        for b in (self.btn_new, self.btn_theme, self.btn_settings, self.btn_pin, self.btn_opacity, self.btn_min, self.btn_close):
            lay.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.window().windowHandle():
            self.window().windowHandle().startSystemMove()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        glass_panel(p, r, 20)
        paint_orb(p, QPointF(27, self.height() / 2), 10.5, self._t)
        f = QFont(self.font())
        f.setPointSizeF(10.8)
        f.setBold(True)
        p.setFont(f)
        p.setPen(P.text_c)
        p.drawText(QRectF(50, 0, 160, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Infinity AI")


# ======================================================================================
#  CHAT CANVAS  (custom-painted transcript: glass bubbles + markdown + selection)
# ======================================================================================
PADS = {"user": (14, 10, 10), "assistant": (14, 10, 5), "error": (14, 10, 10), "tool": (12, 6, 6), "thinking": (0, 0, 0)}


class Msg:
    __slots__ = ("kind", "text", "ver", "doc", "doc_key", "html", "key", "x", "y", "bw", "bh",
                 "tw", "th", "pix", "pix_key", "running", "t0", "lead")

    def __init__(self, kind, text=""):
        self.kind, self.text, self.ver = kind, text, 0
        self.doc, self.doc_key, self.html, self.key = None, None, "", None
        self.x = self.y = self.bw = self.bh = self.tw = self.th = 0
        self.pix, self.pix_key = None, None
        self.running = False
        self.t0 = time.monotonic()
        self.lead = 18 if kind == "tool" else 0

    def set_text(self, text):
        self.text = text
        self.ver += 1


class ChatCanvas(QWidget):
    SIDE, GAP = 6, 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.msgs = []
        self._t = 0.0
        self._stick = True
        self._programmatic = False
        self._cur = None
        self._thinking = None
        self._running_tools = []
        self._sel = None
        self._press_msg = None
        self._press_pos = None
        self._dragged = False
        self._total = 0
        self.forward_to = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMinimumHeight(90)
        self.bar = QScrollBar(Qt.Orientation.Vertical, self)
        self.bar.valueChanged.connect(self._on_scroll)
        self.bar.hide()
        self._font = QFont()
        self._font.setPointSizeF(10.4)
        self._tool_font = QFont()
        self._tool_font.setPointSizeF(9.0)

    # ---------------- content API ----------------
    def set_messages(self, items):
        self.msgs = [Msg(k, t) for k, t in items]
        self._cur = self._thinking = None
        self._running_tools = []
        self._sel = None
        self._stick = True
        self.relayout()

    def add_message(self, kind, text):
        m = Msg(kind, text)
        if self._thinking is not None and kind != "thinking":
            self.msgs.insert(self.msgs.index(self._thinking), m)
        else:
            self.msgs.append(m)
        self.relayout()
        return m

    def stick_bottom(self):
        self._stick = True
        self.relayout()

    def begin_reply(self):
        self._cur = None

    def stream(self, text):
        if self._cur is None:
            self._cur = self.add_message("assistant", text)
        else:
            self._cur.set_text(text)
            self.relayout()

    def show_thinking(self):
        if self._thinking is None:
            self._thinking = Msg("thinking")
            self.msgs.append(self._thinking)
            self.relayout()

    def hide_thinking(self):
        if self._thinking is not None:
            if self._thinking in self.msgs:
                self.msgs.remove(self._thinking)
            self._thinking = None
            self.relayout()

    def add_tools(self, names):
        self.hide_thinking()
        for n in names:
            m = self.add_message("tool", n)
            m.running = True
            self._running_tools.append(m)

    def finish_tools(self):
        for m in self._running_tools:
            m.running = False
        self._running_tools = []
        self.update()

    def finish_all(self):
        self.hide_thinking()
        self.finish_tools()
        self._cur = None

    # ---------------- layout ----------------
    def _font_for(self, kind):
        return self._tool_font if kind == "tool" else self._font

    def _doc(self, m):
        if m.doc is None:
            m.doc = QTextDocument()
            m.doc.setDocumentMargin(0)
            m.doc.setDefaultFont(self._font_for(m.kind))
            m.doc_key = None
        dk = (m.ver, THEME_VER)
        if m.doc_key != dk:
            m.doc.setDefaultStyleSheet(doc_css())
            if m.kind == "assistant":
                m.html = md_to_html(m.text)
            else:
                esc = _html.escape(m.text)
                fam = f"font-family:{MONO};font-size:9pt;" if m.kind == "tool" else ""
                m.html = f'<p style="margin:0;white-space:pre-wrap;{fam}">{esc}</p>'
            m.doc.setHtml(m.html)
            m.doc_key = dk
        return m.doc

    def _measure(self, m, avail):
        key = (avail, m.ver, THEME_VER)
        if m.key == key:
            return
        m.key = key
        m.pix = None
        if m.kind == "thinking":
            m.tw, m.th, m.bw, m.bh = 0, 0, 176, 34
            return
        padx, pt, pb = PADS[m.kind]
        frac = 0.86 if m.kind == "user" else 0.97
        inner_max = max(60, int(avail * frac) - 2 * padx - m.lead)
        doc = self._doc(m)
        doc.setTextWidth(-1)
        wide = "<table" in m.html
        inner = inner_max if wide else min(int(math.ceil(doc.idealWidth())) + 2, inner_max)
        inner = max(inner, 18)
        doc.setTextWidth(inner)
        m.tw = inner
        m.th = int(math.ceil(doc.size().height()))
        m.bw = inner + 2 * padx + m.lead
        m.bh = m.th + pt + pb

    def relayout(self):
        avail = max(120, self.width() - 2 * self.SIDE - 8)
        y = 8
        right = self.width() - self.SIDE - 8
        for m in self.msgs:
            self._measure(m, avail)
            m.y = y
            m.x = right - m.bw if m.kind == "user" else self.SIDE
            y += m.bh + self.GAP
        self._total = (y - self.GAP + 8) if self.msgs else 0
        vh = self.height()
        mx = max(0, self._total - vh)
        self._programmatic = True
        self.bar.setRange(0, mx)
        self.bar.setPageStep(vh)
        self.bar.setSingleStep(40)
        if self._stick:
            self.bar.setValue(mx)
        self._programmatic = False
        self.bar.setVisible(mx > 0)
        self.update()

    def resizeEvent(self, e):
        self.bar.setGeometry(self.width() - 10, 4, 8, max(10, self.height() - 8))
        self.relayout()

    def _on_scroll(self, v):
        if not self._programmatic:
            self._stick = v >= self.bar.maximum() - 4
        self.update()

    def wheelEvent(self, e):
        self.bar.setValue(self.bar.value() - int(e.angleDelta().y() / 2))

    # ---------------- painting ----------------
    def _text_color(self, kind):
        if kind == "user":
            return QColor("#FFFFFF")
        if kind == "tool":
            return P.dim_c
        return P.text_c

    def _pixmap(self, m):
        sel = self._sel if (self._sel and self._sel[0] is m) else None
        skey = (sel[1], sel[2]) if sel else None
        pk = (m.key, skey)
        if m.pix is not None and m.pix_key == pk:
            return m.pix
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(math.ceil(m.tw * dpr)), int(math.ceil(m.th * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        ctx = QAbstractTextDocumentLayout.PaintContext()
        pal = QPalette()
        pal.setColor(QPalette.ColorRole.Text, self._text_color(m.kind))
        ctx.palette = pal
        ctx.clip = QRectF(0, 0, m.tw, m.th)
        if sel and sel[1] != sel[2]:
            cur = QTextCursor(m.doc)
            cur.setPosition(sel[1])
            cur.setPosition(sel[2], QTextCursor.MoveMode.KeepAnchor)
            s = QAbstractTextDocumentLayout.Selection()
            s.cursor = cur
            fmt = QTextCharFormat()
            fmt.setBackground(P.sel_c)
            s.format = fmt
            ctx.selections = [s]
        m.doc.documentLayout().draw(q, ctx)
        q.end()
        m.pix, m.pix_key = pm, pk
        return pm

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        if not self.msgs:
            self._paint_empty(p)
            return
        off, h = self.bar.value(), self.height()
        for m in self.msgs:
            top = m.y - off
            if top + m.bh < -60 or top > h + 60:
                m.pix = None  # free offscreen bitmaps
                continue
            self._paint_msg(p, m, top)

    def _paint_msg(self, p, m, top):
        rect = QRectF(m.x, top, m.bw, m.bh)
        k = m.kind
        if k == "user":
            lg = QLinearGradient(rect.topLeft(), rect.bottomRight())
            lg.setColorAt(0, P.user_a)
            lg.setColorAt(1, P.user_b)
            glass_panel(p, rect, 18, tint=QBrush(lg), smoke=False)
        elif k == "error":
            glass_panel(p, rect, 18, tint=QColor(255, 80, 110, 70))
        elif k == "tool":
            glass_panel(p, rect, min(15.0, rect.height() / 2), strength=0.7)
        elif k == "thinking":
            glass_panel(p, rect, rect.height() / 2)
        else:
            glass_panel(p, rect, 18)

        if k == "thinking":
            for i in range(3):
                ph = math.sin(self._t * 5.0 - i * 0.9) * 0.5 + 0.5
                c = QColor("#FB923C")
                c.setAlpha(int(110 + 145 * ph))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawEllipse(QPointF(rect.x() + 20 + i * 12, rect.center().y()), 3 + ph * 1.4, 3 + ph * 1.4)
            f = QFont(self.font())
            f.setPointSizeF(9.6)
            p.setFont(f)
            p.setPen(P.dim_c)
            p.drawText(QRectF(rect.x() + 60, rect.y(), rect.width() - 66, rect.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       f"Thinking\u2026 {time.monotonic() - m.t0:.1f}s")
            return

        padx, pt, _ = PADS[k]
        if k == "tool":
            cy = rect.center().y()
            pulse = 0.5 + 0.5 * math.sin(self._t * 6.0) if m.running else 0.0
            col = QColor("#FBBF24") if m.running else QColor("#34D399")
            glow = QRadialGradient(QPointF(rect.x() + 12, cy), 9)
            g0, g1 = QColor(col), QColor(col)
            g0.setAlpha(int(100 + 70 * pulse))
            g1.setAlpha(0)
            glow.setColorAt(0, g0)
            glow.setColorAt(1, g1)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(glow))
            p.drawEllipse(QPointF(rect.x() + 12, cy), 9, 9)
            p.setBrush(col)
            p.drawEllipse(QPointF(rect.x() + 12, cy), 3.2 + pulse * 0.8, 3.2 + pulse * 0.8)
        p.drawPixmap(QPointF(rect.x() + padx + m.lead, top + pt), self._pixmap(m))

    def _paint_empty(self, p):
        c = QPointF(self.width() / 2, self.height() / 2 - 28)
        paint_orb(p, c, 30, self._t)
        f = QFont(self.font())
        f.setPointSizeF(15)
        f.setBold(True)
        p.setFont(f)
        p.setPen(P.text_c)
        p.drawText(QRectF(0, c.y() + 54, self.width(), 30), Qt.AlignmentFlag.AlignCenter, "How can I help?")
        f.setPointSizeF(9.8)
        f.setBold(False)
        p.setFont(f)
        p.setPen(P.dim_c)
        p.drawText(QRectF(0, c.y() + 86, self.width(), 22), Qt.AlignmentFlag.AlignCenter,
                   "Type /help to see commands, or drop an image here")

    # ---------------- mouse / selection ----------------
    def _local(self, m, pos):
        padx, pt, _ = PADS[m.kind]
        return QPointF(pos.x() - (m.x + padx + m.lead), pos.y() - (m.y - self.bar.value() + pt))

    def _locate(self, pos):
        off = self.bar.value()
        for m in self.msgs:
            if m.doc is None or m.kind == "thinking":
                continue
            if QRectF(m.x, m.y - off, m.bw, m.bh).contains(pos):
                return m, self._local(m, pos)
        return None, None

    def _hit(self, m, local):
        return m.doc.documentLayout().hitTest(local, Qt.HitTestAccuracy.FuzzyHit)

    def _drop_sel_cache(self):
        if self._sel:
            self._sel[0].pix = None

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        self._drop_sel_cache()
        m, local = self._locate(e.position())
        self._press_pos, self._dragged = e.position(), False
        if m is not None:
            cp = self._hit(m, local)
            self._sel, self._press_msg = (m, cp, cp), m
        else:
            self._sel, self._press_msg = None, None
        self._drop_sel_cache()
        self.update()

    def mouseMoveEvent(self, e):
        if (e.buttons() & Qt.MouseButton.LeftButton) and self._press_msg is not None:
            if (e.position() - self._press_pos).manhattanLength() > 3:
                self._dragged = True
            m = self._press_msg
            cp = self._hit(m, self._local(m, e.position()))
            self._sel = (m, self._sel[1], cp)
            m.pix = None
            self.update()
            return
        m, local = self._locate(e.position())
        if m is None:
            self.unsetCursor()
        elif m.doc.documentLayout().anchorAt(local):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.IBeamCursor)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        m = self._press_msg
        if m is not None and not self._dragged:
            anchor = m.doc.documentLayout().anchorAt(self._local(m, e.position()))
            if anchor:
                QDesktopServices.openUrl(QUrl(anchor))
            self._drop_sel_cache()
            self._sel = None
            self.update()
        self._press_msg = None

    def mouseDoubleClickEvent(self, e):
        m, local = self._locate(e.position())
        self._press_msg = None
        if m is None:
            return
        self._drop_sel_cache()
        cur = QTextCursor(m.doc)
        cur.setPosition(self._hit(m, local))
        cur.select(QTextCursor.SelectionType.WordUnderCursor)
        self._sel = (m, cur.selectionStart(), cur.selectionEnd())
        m.pix = None
        self.update()

    def selected_text(self):
        if not self._sel or self._sel[1] == self._sel[2]:
            return ""
        m, a, b = self._sel
        cur = QTextCursor(m.doc)
        cur.setPosition(a)
        cur.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
        return cur.selectedText().replace("\u2029", "\n").replace("\u2028", "\n")

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.StandardKey.Copy):
            t = self.selected_text()
            if t:
                QApplication.clipboard().setText(t)
            return
        if self.forward_to is not None and e.text():
            self.forward_to.setFocus()
            QApplication.sendEvent(self.forward_to, e)
            return
        super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        m, _ = self._locate(QPointF(e.pos()))
        menu = QMenu(self)
        menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        sel_text = self.selected_text()
        a_sel = menu.addAction("Copy selection")
        a_sel.setEnabled(bool(sel_text))
        a_msg = menu.addAction("Copy message")
        a_msg.setEnabled(m is not None)
        chosen = menu.exec(e.globalPos())
        if chosen is a_sel and sel_text:
            QApplication.clipboard().setText(sel_text)
        elif chosen is a_msg and m is not None:
            QApplication.clipboard().setText(m.text)


# ======================================================================================
#  FRAMELESS GLASS WINDOW
# ======================================================================================
class GlassWindow(QWidget):
    MARGIN, RADIUS = 10, 28

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window | Qt.WindowType.WindowMinimizeButtonHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self._t = 0.0

    def _edges_at(self, pos):
        m = self.MARGIN + 6
        x, y, w, h = pos.x(), pos.y(), self.width(), self.height()
        l, r, t, b = x < m, x > w - m, y < m, y > h - m
        edges = None
        for flag, edge in ((l, Qt.Edge.LeftEdge), (r, Qt.Edge.RightEdge), (t, Qt.Edge.TopEdge), (b, Qt.Edge.BottomEdge)):
            if flag:
                edges = edge if edges is None else edges | edge
        if (l and t) or (r and b):
            cur = Qt.CursorShape.SizeFDiagCursor
        elif (r and t) or (l and b):
            cur = Qt.CursorShape.SizeBDiagCursor
        elif l or r:
            cur = Qt.CursorShape.SizeHorCursor
        elif t or b:
            cur = Qt.CursorShape.SizeVerCursor
        else:
            cur = None
        return edges, cur

    def mouseMoveEvent(self, e):
        _, cur = self._edges_at(e.position().toPoint())
        if cur:
            self.setCursor(cur)
        else:
            self.unsetCursor()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            edges, _ = self._edges_at(e.position().toPoint())
            if edges is not None:
                self.windowHandle().startSystemResize(edges)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        M, R = self.MARGIN, self.RADIUS
        body = QRectF(self.rect()).adjusted(M, M, -M, -M)
        p.setPen(Qt.PenStyle.NoPen)
        for k in range(M):
            p.setBrush(QColor(0, 0, 0, 7))
            p.drawRoundedRect(body.adjusted(-k, -k + 2, k, k + 2), R + k, R + k)
        path = QPainterPath()
        path.addRoundedRect(body, R, R)
        p.save()
        p.setClipPath(path)
        paint_backdrop(p, body, self._t)
        top = QLinearGradient(body.topLeft(), QPointF(body.left(), body.top() + body.height() * 0.28))
        top.setColorAt(0, QColor(255, 255, 255, 34 if P.dark else 80))
        top.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillRect(QRectF(body.left(), body.top(), body.width(), body.height() * 0.28), QBrush(top))
        p.restore()
        glass_rim(p, body, R, 1.4)


# ======================================================================================
#  THE APP
# ======================================================================================
C_READY, C_PENDING, C_INFO, C_THINK, C_WORK, C_TOOL = "#34D399", "#FBBF24", "#60A5FA", "#FB923C", "#FF6B81", "#A78BFA"


class Bridge(QObject):
    event = Signal(str, object)


class ChatBoxApp(GlassWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Infinity AI")
        self.setMinimumSize(340, 340)
        self.resize(480, 640)
        self.setAcceptDrops(True)

        self.bridge = Bridge()
        self.bridge.event.connect(self._on_event)
        self._busy = False
        self._generating = False
        self._silent_command = False
        self._voice_recording = False
        self._voice_stop_requested = False
        self._voice_transcribing = False
        self._voice_error_message = None
        self._voice_path = None
        self._stop_event = threading.Event()
        self._t0 = None
        self._phase, self._phase_color = "Prompt Processing\u2026", C_PENDING
        self._opacity_levels, self._opacity_i = (1.0, 0.9, 0.8, 0.7), 0

        lay = QVBoxLayout(self)
        m = self.MARGIN + 14
        lay.setContentsMargins(m, m, m, m - 2)
        lay.setSpacing(10)

        self.titlebar = TitleBar(self)
        self.canvas = ChatCanvas(self)
        self.chip = AttachChip(self)
        self.input = InputBar(self)
        self.status = StatusLine(self)
        self._audio_input = QAudioInput()
        self._audio_capture = QMediaCaptureSession(self)
        self._audio_capture.setAudioInput(self._audio_input)
        self._audio_recorder = QMediaRecorder(self)
        self._audio_capture.setRecorder(self._audio_recorder)
        self._voice_format = QMediaFormat(QMediaFormat.FileFormat.Wave)
        self._voice_format.setAudioCodec(QMediaFormat.AudioCodec.Wave)
        self._audio_recorder.setMediaFormat(self._voice_format)
        self._audio_recorder.recorderStateChanged.connect(self._on_voice_recorder_state_changed)
        self._audio_recorder.errorOccurred.connect(self._on_voice_recorder_error)
        lay.addWidget(self.titlebar)
        lay.addWidget(self.canvas, 1)
        lay.addWidget(self.chip, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.input)
        lay.addWidget(self.status)
        self.canvas.forward_to = self.input.edit

        tb = self.titlebar
        tb.btn_new.clicked.connect(self._new_chat)
        tb.btn_theme.clicked.connect(self._toggle_theme)
        tb.btn_settings.clicked.connect(self._open_settings)
        tb.btn_pin.toggled.connect(self._toggle_topmost)
        tb.btn_opacity.clicked.connect(self._cycle_opacity)
        tb.btn_min.clicked.connect(self.showMinimized)
        tb.btn_close.clicked.connect(self.close)
        self.input.send.clicked.connect(self._send)
        self.input.edit.submit.connect(self._send)
        self.input.voice.clicked.connect(self._toggle_voice_recording)
        self.input.attach.clicked.connect(self._pick_images)
        self.chip.removed.connect(lambda: self._start(["/remove_imgs"]))

        self._reload()
        self.input.edit.setFocus()
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._tick)
        self._anim.start(50)

    # ---------------- animation / status ----------------
    def _tick(self):
        if self.isMinimized() or not self.isVisible():
            return
        self._t += 0.05
        self.titlebar._t = self._t
        self.canvas._t = self._t
        if self._busy and self._t0 is not None:
            elapsed = time.monotonic() - self._t0
            self.status.set_state(f"{self._phase} {elapsed:.1f}s", self._phase_color, True, self._t)
        else:
            self.status._t = self._t
        self.update()

    def _set_phase(self, phase, color):
        self._phase, self._phase_color = phase, color

    # ---------------- window controls ----------------
    def _toggle_theme(self):
        set_theme(not P.dark)
        self.input.edit.restyle()
        self.canvas.relayout()
        self.update()

    def _open_settings(self):
        if self._busy or self._voice_recording or self._voice_transcribing:
            return
        dialog = SettingsDialog(self)
        dialog.exec()

    def _toggle_topmost(self, on):
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, bool(on))
        self.show()

    def _cycle_opacity(self):
        self._opacity_i = (self._opacity_i + 1) % len(self._opacity_levels)
        v = self._opacity_levels[self._opacity_i]
        self.setWindowOpacity(v)
        self.titlebar.btn_opacity.setToolTip(f"Window opacity: {int(v * 100)}%")

    # ---------------- drag & drop / attach ----------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        if self._busy:
            return
        paths = [u.toLocalFile() for u in e.mimeData().urls()
                 if u.isLocalFile() and u.toLocalFile().lower().endswith(IMAGE_EXTS)]
        if paths:
            self._start([f'/image "{p}"' for p in paths])

    def _pick_images(self):
        if self._busy or self._voice_recording or self._voice_transcribing:
            return
        files, _ = QFileDialog.getOpenFileNames(
            self, "Attach images", "", "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp);;All files (*)")
        if files:
            self._start([f'/image "{p}"' for p in files])

    def _refresh_attachments(self):
        pending = getattr(backend, "msg", "")
        n = 0
        if isinstance(pending, list):
            n = sum(1 for x in pending if isinstance(x, dict) and x.get("type") == "image_url")
        self.chip.set_count(n)

    # ---------------- history helpers ----------------
    def _reload(self):
        self.canvas.set_messages(history_to_items(history.history))

    def _add_prompt_to_history(self, prompt):
        pending = getattr(backend, "msg", "")
        # (/clear in main.py can leave a dict in backend.msg - only a list means real attachments)
        if isinstance(pending, list) and pending:
            content = list(pending)
            content.append({"type": "text", "text": prompt})
        else:
            content = prompt
        history.history.append({"role": "user", "content": content})
        backend.msg = ""

    # ---------------- sending ----------------
    def _send(self):
        if self._voice_recording or self._voice_transcribing:
            return
        if self._busy:
            if self._generating:
                self._stop_generation()
            return
        prompt = self.input.edit.toPlainText().strip()
        if not prompt:
            return
        self.input.edit.clear()
        if prompt.lower() in ("/exit", "/bye"):
            self.close()
            return
        self._start([prompt])

    def _new_chat(self):
        if self._busy or self._voice_recording or self._voice_transcribing:
            return
        answer = QMessageBox.question(
            self,
            "New chat",
            "Start a new chat? This erases the current conversation context.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._start(["/del"], silent_command=True)

    def _toggle_voice_recording(self):
        if self._busy or self._voice_transcribing:
            return
        if self._voice_recording:
            self._voice_recording = False
            self._voice_stop_requested = True
            self.input.voice.setChecked(False)
            self.input.voice.setEnabled(False)
            self.input.voice.setToolTip("Finishing voice recording")
            self.status.set_state("Finishing voice recording\u2026", C_INFO, True, self._t)
            self._audio_recorder.stop()
            return

        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            self._show_voice_error("No microphone is available.")
            return
        if not self._voice_format.isSupported(QMediaFormat.ConversionMode.Encode):
            self._show_voice_error("WAV recording is not supported by this system's audio backend.")
            return

        path = None
        try:
            descriptor, path = tempfile.mkstemp(prefix="infinity-voice-", suffix=".wav")
            os.close(descriptor)
            os.remove(path)
            self._voice_path = path
            self._voice_stop_requested = False
            self._voice_error_message = None
            self._audio_input.setDevice(device)
            self._audio_recorder.setOutputLocation(QUrl.fromLocalFile(path))
            self._voice_recording = True
            self.input.voice.setChecked(True)
            self.input.voice.setToolTip("Stop voice recording")
            self.input.send.setEnabled(False)
            self.input.attach.setEnabled(False)
            self.status.set_state("Recording\u2026 click the microphone to stop", C_WORK, True, self._t)
            self._audio_recorder.record()
        except Exception as err:
            self._voice_path = None
            if path and os.path.exists(path):
                self._remove_voice_file(path)
            self._show_voice_error(f"Could not start microphone recording: {err}")

    def _on_voice_recorder_state_changed(self, state):
        if state != QMediaRecorder.RecorderState.StoppedState or not self._voice_path:
            return
        if self._voice_error_message:
            message = self._voice_error_message
            self._voice_error_message = None
            path = self._voice_path
            self._voice_path = None
            self._remove_voice_file(path)
            self._show_voice_error(message)
            return
        if self._voice_recording:
            path = self._voice_path
            self._voice_path = None
            self._remove_voice_file(path)
            self._show_voice_error("The microphone recording stopped unexpectedly.")
            return
        if not self._voice_stop_requested:
            return

        path = self._voice_path
        self._voice_path = None
        self._voice_stop_requested = False
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            self._remove_voice_file(path)
            self._show_voice_error("No audio was captured.")
            return

        self._voice_transcribing = True
        self.input.voice.setToolTip("Transcribing voice locally")
        self.status.set_state("Transcribing locally with Whisper medium.en\u2026", C_INFO, True, self._t)
        threading.Thread(target=self._voice_transcription_worker, args=(path,), daemon=True).start()

    def _on_voice_recorder_error(self, error, message):
        if error == QMediaRecorder.Error.NoError:
            return
        self._voice_recording = False
        self._voice_stop_requested = False
        self._voice_error_message = f"Voice recording failed: {message or self._audio_recorder.errorString()}"
        if self._audio_recorder.recorderState() == QMediaRecorder.RecorderState.StoppedState:
            if self._voice_path:
                self._on_voice_recorder_state_changed(QMediaRecorder.RecorderState.StoppedState)
            else:
                error_message = self._voice_error_message
                self._voice_error_message = None
                self._show_voice_error(error_message)
        else:
            self._audio_recorder.stop()

    def _voice_transcription_worker(self, path):
        try:
            result = backend.transcribe(path)
        except Exception as err:
            result = {"status": "error", "msg": f"{type(err).__name__}: {err}"}
        self.bridge.event.emit("voice_transcription_done", {"path": path, "result": result})

    def _finish_voice_transcription(self, data):
        self._remove_voice_file(data["path"])
        result = data["result"]
        self._voice_transcribing = False
        self.input.voice.setToolTip("Start voice input")

        if result.get("status") == "success":
            transcript = str(result.get("msg") or "").strip()
            if transcript:
                existing = self.input.edit.toPlainText().rstrip()
                self.input.edit.setPlainText(f"{existing}\n{transcript}" if existing else transcript)
                self.input.edit.setFocus()
            else:
                self.canvas.add_message("error", "No speech was recognized.")
        else:
            self.canvas.add_message("error", f"Voice transcription failed: {result.get('msg', 'Unknown error')}")

        if not self._busy:
            self.input.voice.setEnabled(True)
            self.input.attach.setEnabled(True)
            self.input.send.setEnabled(bool(self.input.edit.toPlainText().strip()))
            self.status.set_state("Ready", C_READY, False, self._t)

    def _show_voice_error(self, message):
        self._voice_recording = False
        self._voice_stop_requested = False
        self._voice_transcribing = False
        self.input.voice.setChecked(False)
        self.input.voice.setToolTip("Start voice input")
        if not self._busy:
            self.input.voice.setEnabled(True)
            self.input.attach.setEnabled(True)
            self.input.send.setEnabled(bool(self.input.edit.toPlainText().strip()))
            self.status.set_state("Ready", C_READY, False, self._t)
        self.canvas.add_message("error", message)

    def _remove_voice_file(self, path):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as err:
            utils.log(line=f"Could not remove temporary voice recording {path}: {err}", level="ERROR")

    def _start(self, prompts, silent_command=False):
        if self._voice_recording or self._voice_transcribing:
            return
        self._busy = True
        self._generating = False
        self._silent_command = silent_command
        self._stop_event = threading.Event()
        self.input.send.setEnabled(False)
        self.input.send.set_kind("send", "Send")
        self.input.attach.setEnabled(False)
        self.input.voice.setEnabled(False)
        self._t0 = time.monotonic()
        self._set_phase("Prompt Processing\u2026", C_PENDING)
        first = prompts[0]
        if first.startswith("/"):
            if not silent_command:
                self.canvas.add_message("user", first)
        else:
            self._add_prompt_to_history(first)
            self._reload()
        self.canvas.stick_bottom()
        threading.Thread(target=self._worker, args=(prompts, self._stop_event), daemon=True).start()

    # ---------------- worker thread (backend) ----------------
    def _stop_generation(self):
        if not self._busy or not self._generating:
            return
        self._stop_event.set()
        self._generating = False
        self.input.send.set_kind("send", "Send")
        self.input.send.setEnabled(False)

    def _worker(self, prompts, stop_event):
        emit = self.bridge.event.emit
        try:
            for prompt in prompts:
                if stop_event.is_set():
                    break
                self._process_prompt(prompt, stop_event)
        except Exception as err:
            emit("error", str(err) or type(err).__name__)
        finally:
            emit("done", None)

    def _process_prompt(self, prompt, stop_event):
        emit = self.bridge.event.emit
        if prompt.startswith("/"):
            emit("command_processing", None)
            feedback = run_command(_norm_cmd(prompt.strip()))
            if feedback:
                emit("redraw", None)
                emit("command_feedback", {"prompt": prompt, "text": str(feedback)})
                return
            self._add_prompt_to_history(prompt)
            emit("redraw", None)

        emit("prompt_processing", None)
        utils.save_history(history.history)

        errors = 0
        while True:
            if stop_event.is_set():
                break
            tool_dict, visible = None, False
            thinking_sent = tool_sent = False
            last = sent = ""
            last_emit = 0.0
            emit("reply_start", None)
            emit("prompt_processing", None)
            stream = generate()
            stream_completed = False
            while True:
                try:
                    update = next(stream)
                except StopIteration:
                    stream_completed = True
                    break
                if update.get("thinking") is True and not visible and not thinking_sent:
                    emit("thinking", None)
                    thinking_sent = True
                if update.get("tool_call") and not tool_sent:
                    emit("tool_call", None)
                    tool_sent = True
                content = update.get("content") or ""
                if content and content != last:
                    last, visible = content, True
                    now = time.monotonic()
                    if now - last_emit >= 0.04:
                        emit("stream", content)
                        sent, last_emit = content, now
                if update.get("tools") is not None:
                    tool_dict = update["tools"]
                    visible = True
                if stop_event.is_set():
                    break
            if stop_event.is_set() and not stream_completed:
                stream.close()
            if last and last != sent:
                emit("stream", last)
            emit("generation_done", None)

            if stop_event.is_set():
                if last and not stream_completed:
                    history.history.append({"role": "assistant", "content": last})
                history.user_turn = True
                utils.save_history(history.history)
                return

            if not tool_dict:
                break
            if tool_dict.get("error"):
                emit("error", tool_dict["error"])
                errors += 1
                if errors >= 3:
                    break
                continue
            errors = 0
            names = [f"{v.get('name', '?')}({_short(v.get('arguments_str', ''))})" for v in tool_dict.values()]
            emit("tools_start", names)
            execute_tools(tool_dict)
            emit("tools_done", None)

        utils.save_history(history.history)

    # ---------------- GUI-thread event handling ----------------
    def _on_event(self, name, value):
        c = self.canvas
        if name == "reply_start":
            c.begin_reply()
            self._generating = True
            self.input.send.set_kind("stop", "Stop generating")
            self.input.send.setEnabled(True)
        elif name == "prompt_processing":
            self._set_phase("Prompt Processing\u2026", C_PENDING)
        elif name == "command_processing":
            self._set_phase("Command Processing\u2026", C_INFO)
        elif name == "thinking":
            c.show_thinking()
            self._set_phase("Thinking\u2026", C_THINK)
        elif name == "stream":
            c.hide_thinking()
            self._set_phase("Working\u2026", C_WORK)
            c.stream(value)
        elif name == "tool_call":
            c.hide_thinking()
            self._set_phase("Calling Tool\u2026", C_TOOL)
        elif name == "tools_start":
            c.add_tools(value)
        elif name == "tools_done":
            c.finish_tools()
        elif name == "generation_done":
            self._generating = False
            self.input.send.set_kind("send", "Send")
            self.input.send.setEnabled(False)
        elif name == "error":
            c.hide_thinking()
            c.add_message("error", str(value))
        elif name == "redraw":
            self._reload()
        elif name == "command_feedback":
            if not self._silent_command:
                c.add_message("user", value["prompt"])
                c.add_message("assistant", value["text"])
        elif name == "voice_transcription_done":
            self._finish_voice_transcription(value)
        elif name == "done":
            c.finish_all()
            self._busy = False
            self._generating = False
            self._silent_command = False
            self._t0 = None
            self.input.send.set_kind("send", "Send")
            self.input.send.setEnabled(True)
            self.input.attach.setEnabled(True)
            self.input.voice.setEnabled(True)
            self.status.set_state("Ready", C_READY, False, self._t)
            self._refresh_attachments()
            self.input.edit.setFocus()


# ======================================================================================
#  ENTRY POINT
# ======================================================================================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    base = QFont()
    base.setFamilies(["Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue", "Arial"])
    base.setPointSizeF(10.0)
    app.setFont(base)
    set_theme(system_is_dark())
    window = ChatBoxApp()
    window.input.edit.restyle()
    window.show()
    sys.exit(app.exec())