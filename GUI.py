import html as _html
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
import wave

from PySide6.QtCore import (
    QEasingCurve,
    QObject,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QIntValidator,
    QAbstractTextDocumentLayout,
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QCursor,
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
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QLayout,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollBar,
    QStackedWidget,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from markdown_it import MarkdownIt
import mss
import requests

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
    """Black, white and neutral greys only."""

    def __init__(self, dark=True):
        self.dark = True
        self.glass_top, self.glass_bot = QColor(255, 255, 255, 14), QColor(255, 255, 255, 4)
        self.smoke = QColor(0, 0, 0, 210)
        self.rim_hi, self.rim_lo, self.rim_hi2 = QColor(255, 255, 255, 105), QColor(255, 255, 255, 20), QColor(255, 255, 255, 55)
        self.sheen, self.glow = 12, 6
        self.text_c, self.dim_c = _qc("#FFFFFF"), _qc("#A1A1A6")
        self.link = "#FFFFFF"
        self.accent = _qc("#FFFFFF")
        self.user_a, self.user_b = QColor(58, 58, 60), QColor(44, 44, 46)
        self.sel_c = QColor(255, 255, 255, 70)
        self.code_bg, self.inline_code = "#1C1C1E", "rgba(255,255,255,14%)"
        self.pyg_style = "bw"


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
    bg = "#08090B" if d else "#F4F6FF"
    fg = "#FFFFFF" if d else "#1A2042"
    bd = "rgba(255,255,255,42)" if d else "rgba(60,80,160,55)"
    field_bg = "rgba(255,255,255,8)" if d else "rgba(30,40,100,8)"
    button_bg = "rgba(255,255,255,10)" if d else "rgba(30,40,100,8)"
    hover_bg = "rgba(255,255,255,22)" if d else "rgba(255,255,255,40)"
    handle = "rgba(255,255,255,70)" if d else "rgba(70,90,180,115)"
    return f"""
    QToolTip {{ background:{bg}; color:{fg}; border:1px solid {bd}; padding:4px 8px; }}
    QDialog {{ background:{bg}; color:{fg}; }}
    QLineEdit, QTextEdit {{ color:{fg}; background:{field_bg}; border:1px solid {bd}; border-radius:7px; padding:5px; }}
    QCheckBox {{ color:{fg}; }}
    QMenu {{ background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:10px; padding:5px; }}
    QMenu::item {{ padding:6px 22px; border-radius:6px; }}
    QMenu::item:selected {{ background:rgba(255,255,255,45); }}
    QMenu::item:disabled {{ color:rgba(150,150,150,150); }}
    QLabel {{ color:{fg}; background:transparent; }}
    QPushButton {{ color:{fg}; background:{button_bg}; border:1px solid {bd}; border-radius:11px; padding:6px 12px; }}
    QPushButton:hover {{ background:{hover_bg}; }}
    QPushButton:disabled {{ color:rgba(150,150,150,145); }}
    QSpinBox {{ color:{fg}; background:{field_bg}; border:1px solid {bd}; border-radius:8px; padding:5px; }}
    QSpinBox::up-button, QSpinBox::down-button {{ background:{button_bg}; border-left:1px solid {bd}; width:18px; }}
    QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background:{hover_bg}; }}
    QSpinBox QLineEdit {{ border:none; padding:0px; background:transparent; }}
    QScrollBar:vertical {{ background:transparent; width:8px; margin:2px 1px; }}
    QScrollBar::handle:vertical {{ background:{handle}; border-radius:3px; min-height:28px; }}
    QScrollBar::handle:vertical:hover {{ background:rgba(255,255,255,150); }}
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
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FFFFFF"))
    p.drawEllipse(c, r, r)
    if glyph:
        f = QFont()
        f.setPointSizeF(max(6.0, r * 0.95))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#000000"))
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
        teeth, outer, inner = 8, k * 1.55, k * 1.14
        step = 2 * math.pi / teeth
        gear = QPainterPath()
        gear.setFillRule(Qt.FillRule.OddEvenFill)
        for i in range(teeth):
            # each tooth: rise, flat top, fall, then the valley before the next one
            for j, (turn, rad) in enumerate(((-0.30, inner), (-0.18, outer), (0.18, outer), (0.30, inner))):
                a = (i + turn) * step
                point = c + P_(math.cos(a) * rad, math.sin(a) * rad)
                if i == 0 and j == 0:
                    gear.moveTo(point)
                else:
                    gear.lineTo(point)
        gear.closeSubpath()
        gear.addEllipse(c, k * 0.55, k * 0.55)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPath(gear)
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
    elif kind in ("left", "right"):
        direction = -1 if kind == "left" else 1
        tip = c + P_(direction * k, 0)
        p.drawLine(c + P_(-direction * k, 0), tip)
        p.drawLine(tip, tip + P_(-direction * k * 0.65, -k * 0.7))
        p.drawLine(tip, tip + P_(-direction * k * 0.65, k * 0.7))
    elif kind in ("expand", "collapse"):
        sign = 1 if kind == "expand" else -1
        p.drawLine(c + P_(-k, -k * sign), c + P_(-k * 0.25, -k * sign))
        p.drawLine(c + P_(-k, -k * sign), c + P_(-k, -k * 0.25 * sign))
        p.drawLine(c + P_(k, k * sign), c + P_(k * 0.25, k * sign))
        p.drawLine(c + P_(k, k * sign), c + P_(k, k * 0.25 * sign))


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
            tint = QBrush(QColor("#FFFFFF"))
        elif self.isChecked():
            tint = QColor(P.accent.red(), P.accent.green(), P.accent.blue(), 55)
        elif self._hover and enabled:
            tint = QColor(255, 255, 255, 48 if P.dark else 120)
        if self.isDown() and enabled:
            r = r.adjusted(1, 1, -1, -1)
        if self.accent and enabled:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tint)
            p.drawEllipse(r)
        else:
            glass_panel(p, r, r.height() / 2, tint=tint, strength=0.9 if enabled else 0.5)
        col = QColor("#000000") if (self.accent and enabled) else QColor(P.text_c)
        if not enabled:
            col.setAlpha(110)
        draw_icon(p, self.kind, r, col)


class StatusLine(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self.text, self.color, self.busy, self._t = "Ready", QColor("#34D399"), False, 0.0
        self.used, self.limit, self.buffer = 0, 0, 0

    def set_tokens(self, used, limit, buffer):
        if (used, limit, buffer) == (self.used, self.limit, self.buffer):
            return
        self.used, self.limit, self.buffer = used, limit, buffer
        share = used / limit * 100 if limit else 0
        self.setToolTip(f"Context: {used:,} / {limit:,} tokens ({share:.1f}%)")
        self.update()

    def _paint_tokens(self, p, f):
        """Ring plus short count at the right edge. Returns the width taken."""
        if not self.limit:
            return 0
        used = self.used
        label = (f"{used / 1_000_000:.1f}M" if used >= 999_950 else
                 f"{used / 1000:.1f}k" if used >= 1000 else str(used))
        width = QFontMetrics(f).horizontalAdvance(label) + 2
        x = self.width() - width - 4
        p.setPen(P.dim_c)
        p.drawText(QRectF(x, 0, width, self.height()), Qt.AlignmentFlag.AlignVCenter, label)
        ring = QRectF(x - 20, self.height() / 2 - 6.5, 13, 13)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 55), 2.2))
        p.drawEllipse(ring)
        share = min(1.0, used / self.limit)
        # red once main.py starts warning (limit minus buffer), amber from 75%
        color = ("#FF6B81" if used >= self.limit - self.buffer else
                 "#FBBF24" if share >= 0.75 else "#FFFFFF")
        if used:
            p.setPen(QPen(QColor(color), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(ring, 90 * 16, -max(8, round(share * 360)) * 16)
        return width + 30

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
        room = self.width() - 40 - self._paint_tokens(p, f)
        p.setPen(P.dim_c)
        p.drawText(QRectF(32, 0, room, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   QFontMetrics(f).elidedText(self.text, Qt.TextElideMode.ElideRight, int(room)))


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
    steer = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.document().setDocumentMargin(3)
        self.setPlaceholderText("Message Infinity\u2026")
        self.viewport().setAutoFillBackground(False)
        self.setFixedHeight(28)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def _fit(self, size):
        self.setFixedHeight(int(min(max(size.height() + 4, 28), 120)))

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.steer.emit()
            else:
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
            f"QTextEdit {{ background: transparent; border: none; padding: 0px; color: {P.text_c.name()};"
            f" selection-background-color: rgba(255,255,255,70); }}"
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


class PendingPanel(QWidget):
    """Messages waiting on the running reply, plus the Queue and Steer buttons."""

    queue_clicked = Signal()
    steer_clicked = Signal()
    remove_clicked = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(3)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(2)
        lay.addLayout(self.rows)
        self.actions = QWidget()
        bar = QHBoxLayout(self.actions)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addStretch(1)
        for label, tip, signal in (
            ("Queue", "Send after this reply finishes (Enter)", self.queue_clicked),
            ("Steer", "Add at the next tool step (Ctrl+Enter)", self.steer_clicked),
        ):
            button = QPushButton(label)
            button.setToolTip(tip)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _=False, sig=signal: sig.emit())
            bar.addWidget(button)
        lay.addWidget(self.actions)
        self._shown = None
        self.hide()

    def refresh(self, steering, queued, can_act):
        items = [("steer", i, t) for i, t in enumerate(steering)] + [("queue", i, t) for i, t in enumerate(queued)]
        if items != self._shown:
            self._shown = items
            while self.rows.count():
                widget = self.rows.takeAt(0).widget()
                widget.hide()
                widget.deleteLater()
            for kind, index, text in items[:3]:
                row = QWidget()
                line = QHBoxLayout(row)
                line.setContentsMargins(6, 0, 0, 0)
                name = "Steering" if kind == "steer" else "Queued"
                label = QLabel(f"{name}: {_short(' '.join(text.split()), 44)}")
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setMinimumWidth(1)
                label.setToolTip(text[:600])
                close = QPushButton("\u2715")
                close.setFixedSize(24, 20)
                close.setStyleSheet("padding: 0px;")
                close.setToolTip("Remove")
                close.clicked.connect(lambda _=False, k=kind, i=index: self.remove_clicked.emit(k, i))
                line.addWidget(label, 1)
                line.addWidget(close)
                self.rows.addWidget(row)
            if len(items) > 3:
                self.rows.addWidget(QLabel(f"+{len(items) - 3} more"))
        self.actions.setVisible(can_act)
        self.setVisible(bool(items) or can_act)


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
        self.weather_city = QLineEdit(str(self.original.get("weather_city", "")))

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
        form.addRow("Weather City", self.weather_city)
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
            "weather_city": self.weather_city.text().strip(),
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
        self.setFixedHeight(36)
        self._t = 0.0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(30, 0, 2, 0)
        lay.setSpacing(4)
        self.btn_prev = GlassButton("left", 25, "Previous mode")
        self.mode_label = QLabel("Standby")
        self.mode_label.setMinimumWidth(76)
        self.mode_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_next = GlassButton("right", 25, "Next mode")
        lay.addWidget(self.btn_prev)
        lay.addWidget(self.mode_label)
        lay.addWidget(self.btn_next)
        lay.addStretch(1)
        self.btn_new = GlassButton("plus", 25, "New chat")
        self.btn_settings = GlassButton("settings", 25, "Settings")
        self.btn_tall = GlassButton("expand", 25, "Taller chat")
        self.btn_pin = GlassButton("pin", 25, "Always on top", checkable=True)
        self.btn_min = GlassButton("min", 25, "Minimize to top edge")
        self.btn_close = GlassButton("close", 25, "Close")
        for b in (self.btn_new, self.btn_tall, self.btn_settings, self.btn_pin, self.btn_min, self.btn_close):
            lay.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_mode(self, name):
        self.mode_label.setText(name)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        paint_orb(p, QPointF(14, self.height() / 2), 8.5, self._t)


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
        self._preview = {}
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
        self._preview = {}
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

    def reason(self, text):
        self.show_thinking()
        self._thinking.text = text
        self.update()

    def preview_tool(self, key, text):
        m = self._preview.get(key)
        if m is None:
            self.hide_thinking()
            m = self._preview[key] = self.add_message("tool", text)
            m.running = True
        else:
            m.set_text(text)
            self.relayout()

    def _drop_previews(self):
        self.msgs = [m for m in self.msgs if m not in self._preview.values()]
        self._preview = {}

    def add_tools(self, names):
        self.hide_thinking()
        self._drop_previews()
        for n in names:
            m = self.add_message("tool", n)
            m.running = True
            self._running_tools.append(m)

    def finish_tools(self, results=()):
        for m, result in zip(self._running_tools, results):
            if result:
                m.set_text(f"{m.text}\n\u2192 {result}")
        for m in self._running_tools + list(self._preview.values()):
            m.running = False
        self._running_tools = []
        self.relayout()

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
            m.tw, m.th, m.bw, m.bh = 0, 0, avail, 32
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
            f.setPointSizeF(9.4)
            p.setFont(f)
            p.setPen(P.dim_c)
            room = int(rect.width() - 70)
            line = m.text or f"Thinking\u2026 {time.monotonic() - m.t0:.1f}s"
            p.drawText(QRectF(rect.x() + 58, rect.y(), room, rect.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(f).elidedText(line, Qt.TextElideMode.ElideLeft, room))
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
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = min(r.height() / 2, 34)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(r, radius, radius)


# ======================================================================================
#  THE APP
# ======================================================================================
C_READY, C_PENDING, C_INFO, C_THINK, C_WORK, C_TOOL = "#34D399", "#FBBF24", "#60A5FA", "#FB923C", "#FF6B81", "#FFFFFF"


def _tail(text, n=400):
    return re.sub(r"\s+", " ", text[-n:]).strip()


class Bridge(QObject):
    event = Signal(str, object)


def _time_text(seconds):
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    text = f"{rest // 60:02d}:{rest % 60:02d}"
    return f"{hours}:{text}" if hours else text


def play_ding():
    """Two soft bell strikes, synthesised so no sound file has to ship with the app."""
    if sys.platform != "win32":
        QApplication.beep()
        return
    try:
        import winsound

        path = os.path.join(tempfile.gettempdir(), "infinity-ding.wav")
        rate, frames = 44100, bytearray()
        for i in range(int(rate * 1.6)):
            t, value = i / rate, 0.0
            for start, freq in ((0.0, 1318.5), (0.28, 1046.5)):
                u = t - start
                if u >= 0:
                    ring = math.sin(math.tau * freq * u) + 0.35 * math.sin(math.tau * freq * 2.76 * u)
                    value += ring * math.exp(-4.0 * u) * min(1.0, u / 0.004)
            frames += int(max(-1.0, min(1.0, value * 0.35)) * 32767).to_bytes(2, "little", signed=True)
        with wave.open(path, "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes(bytes(frames))
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    except (ImportError, OSError, RuntimeError):
        QApplication.beep()


def _clock_12h(now=None):
    """('9:05', 'PM'), independent of the system locale."""
    now = now or time.localtime()
    return f"{now.tm_hour % 12 or 12}:{now.tm_min:02d}", "AM" if now.tm_hour < 12 else "PM"


class StandbyPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addStretch(1)
        self.clock = QLabel()
        self.clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock.setStyleSheet("font-size: 38pt; font-weight: 600;")
        self.date = QLabel()
        self.date.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.date.setStyleSheet("font-size: 11pt;")
        layout.addWidget(self.clock)
        layout.addWidget(self.date)
        layout.addStretch(1)
        self.tick()

    def tick(self):
        now = time.localtime()
        clock, half = _clock_12h(now)
        self.clock.setText(f'{clock}<span style="font-size:17pt;"> {half}</span>')
        self.date.setText(time.strftime("%A, %B %d", now))


class WeatherPage(QWidget):
    refresh_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.addStretch(1)
        self.city = QLabel("Weather")
        self.city.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.city.setStyleSheet("font-size: 15pt; font-weight: 600;")
        self.conditions = QLabel("Configure a city in Settings to get current weather.")
        self.conditions.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.conditions.setWordWrap(True)
        self.refresh = QPushButton("Refresh weather")
        self.refresh.setMinimumHeight(36)
        self.refresh.clicked.connect(self.refresh_requested.emit)
        layout.addWidget(self.city)
        layout.addWidget(self.conditions)
        layout.addSpacing(8)
        layout.addWidget(self.refresh, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)

    def set_loading(self, city):
        self.city.setText(city)
        self.conditions.setText("Getting current weather\u2026")
        self.refresh.setEnabled(False)

    def set_result(self, city, text):
        self.city.setText(city)
        self.conditions.setText(text)
        self.refresh.setEnabled(True)

    def set_error(self, message):
        self.conditions.setText(message)
        self.refresh.setEnabled(True)


class TimerRing(QWidget):
    """A dial of tick marks; the lit arc is the time still left."""

    TICKS = 120

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(220, 220)
        self.text, self.caption, self.fraction = "05:00", "", 1.0

    def setText(self, text):
        self.text = text
        self.update()

    def set_state(self, fraction, caption):
        self.fraction, self.caption = max(0.0, min(1.0, fraction)), caption
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) - 4
        mid = QPointF(self.width() / 2, self.height() / 2)
        outer, inner = side / 2, side / 2 - side * 0.065
        lit = self.fraction * self.TICKS
        for i in range(self.TICKS):
            a = math.tau * i / self.TICKS - math.pi / 2
            # the leading tick fades out, so the sweep looks continuous
            level = max(0.0, min(1.0, lit - i))
            col = QColor(255, 255, 255, int(40 + 215 * level))
            p.setPen(QPen(col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            v = QPointF(math.cos(a), math.sin(a))
            p.drawLine(mid + v * inner, mid + v * outer)
        f = QFont(self.font())
        f.setPixelSize(int(side * (0.15 if ":" not in self.text else 0.21 if len(self.text) <= 5 else 0.17)))
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(P.text_c)
        p.drawText(QRectF(0, mid.y() - side * 0.17, self.width(), side * 0.34),
                   Qt.AlignmentFlag.AlignCenter, self.text)
        f.setPixelSize(int(side * 0.065))
        f.setWeight(QFont.Weight.Normal)
        p.setFont(f)
        p.setPen(P.dim_c)
        p.drawText(QRectF(0, mid.y() + side * 0.14, self.width(), side * 0.12),
                   Qt.AlignmentFlag.AlignCenter, self.caption)


class TimerPage(QWidget):
    finished = Signal()
    ALERT_SECONDS = 5.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 300
        self.remaining = 300.0
        self.deadline = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.tick)
        self.total = 300.0
        self.alert_until = 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(8)
        self.display = TimerRing()

        def row(*items):
            line = QHBoxLayout()
            line.setSpacing(8)
            for text, slot in items:
                button = QPushButton(text)
                button.setMinimumHeight(34)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(slot)
                line.addWidget(button, 1)
            return line

        fields = QHBoxLayout()
        fields.setSpacing(6)
        fields.addStretch(1)
        self.fields = []
        for unit, initial in (("h", "0"), ("m", "5"), ("s", "0")):
            field = QLineEdit(initial)
            field.setValidator(QIntValidator(0, 999, field))
            field.setMaxLength(3)
            field.setAlignment(Qt.AlignmentFlag.AlignCenter)
            field.setFixedSize(64, 34)
            field.textEdited.connect(self._read_fields)
            field.returnPressed.connect(self.toggle)
            self.fields.append(field)
            fields.addWidget(field)
            fields.addWidget(QLabel(unit))
            fields.addSpacing(4)
        fields.addStretch(1)

        controls = row(("\u22121 min", lambda: self.adjust(-60)), ("Start", self.toggle),
                       ("Reset", self.reset), ("+1 min", lambda: self.adjust(60)))
        self.action = controls.itemAt(1).widget()
        layout.addWidget(self.display, 1)
        layout.addLayout(fields)
        layout.addLayout(controls)

    def set_duration(self, seconds, sync=True):
        self.duration = max(0, min(seconds, 24 * 3600 - 1))
        if sync:
            hours, rest = divmod(self.duration, 3600)
            for field, value in zip(self.fields, (hours, rest // 60, rest % 60)):
                field.setText(str(value))
        self.reset()

    def _read_fields(self, _=None):
        hours, minutes, seconds = (int(f.text() or 0) for f in self.fields)
        self.set_duration(hours * 3600 + minutes * 60 + seconds, sync=False)

    def _lock_fields(self, locked):
        for field in self.fields:
            field.setEnabled(not locked)

    def adjust(self, delta):
        if self.timer.isActive():
            self.deadline = max(time.monotonic(), self.deadline + delta)
            self.total = max(1.0, self.total + delta, self.deadline - time.monotonic())
            self.tick()
        else:
            self.set_duration(int(math.ceil(self.remaining or self.duration)) + delta)

    def reset(self):
        self.timer.stop()
        self.alert_until = 0.0
        self._lock_fields(False)
        self.remaining = float(self.duration)
        self.total = max(1.0, self.remaining)
        self.display.setText(_time_text(self.duration))
        self.display.set_state(1.0, "Ready" if self.duration else "Enter a time")
        self.action.setText("Start")

    def toggle(self):
        if self.timer.isActive():
            self.remaining = max(0.0, self.deadline - time.monotonic())
            self.timer.stop()
            self._lock_fields(False)
            self.action.setText("Resume")
            self.display.set_state(self.remaining / self.total, "Paused")
            return
        if self.remaining <= 0:
            self.remaining = self.total = float(self.duration)
        if self.remaining <= 0:
            self.display.set_state(1.0, "Enter a time")
            return
        self.alert_until = 0.0
        self._lock_fields(True)
        if self.window().focusWidget() in self.fields:
            self.window().focusWidget().clearFocus()
        self.deadline = time.monotonic() + self.remaining
        self.timer.start()
        self.action.setText("Pause")
        self.tick()

    def tick(self):
        self.remaining = max(0.0, self.deadline - time.monotonic())
        self.display.setText(_time_text(math.ceil(self.remaining)))
        clock, half = _clock_12h(time.localtime(time.time() + self.remaining))
        self.display.set_state(self.remaining / self.total, f"Ends {clock} {half}")
        if self.remaining <= 0:
            self.timer.stop()
            self.action.setText("Start")
            self.display.setText("Time\u2019s up")
            self.display.set_state(0.0, "")
            self._lock_fields(False)
            play_ding()
            self.alert_until = time.monotonic() + self.ALERT_SECONDS
            self.finished.emit()


class StopwatchPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.addStretch(1)
        self.display = QLabel("00:00.0")
        self.display.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.display.setStyleSheet("font-size: 38pt; font-weight: 600;")
        buttons = QHBoxLayout()
        self.action = QPushButton("Start")
        self.reset = QPushButton("Reset")
        self.action.setMinimumHeight(38)
        self.reset.setMinimumHeight(38)
        self.action.clicked.connect(self.toggle)
        self.reset.clicked.connect(self.reset_watch)
        buttons.addStretch(1)
        buttons.addWidget(self.action)
        buttons.addWidget(self.reset)
        buttons.addStretch(1)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.tick)
        self.started_at = 0.0
        self.elapsed = 0.0
        layout.addWidget(self.display)
        layout.addLayout(buttons)
        layout.addStretch(1)

    def toggle(self):
        if self.timer.isActive():
            self.elapsed += time.monotonic() - self.started_at
            self.timer.stop()
            self.action.setText("Resume")
        else:
            self.started_at = time.monotonic()
            self.timer.start()
            self.action.setText("Pause")
        self.tick()

    def reset_watch(self):
        self.timer.stop()
        self.elapsed = 0.0
        self.action.setText("Start")
        self.tick()

    def tick(self):
        value = self.elapsed
        if self.timer.isActive():
            value += time.monotonic() - self.started_at
        whole = int(value)
        self.display.setText(f"{whole // 60:02d}:{whole % 60:02d}.{int(value * 10) % 10}")


class MediaPage(QWidget):
    media_action = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.addStretch(1)
        heading = QLabel("System media")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.setStyleSheet("font-size: 15pt; font-weight: 600;")
        controls = QHBoxLayout()
        for label, action in (("Previous", "previous"), ("Play / Pause", "play_pause"), ("Next", "next")):
            button = QPushButton(label)
            button.setMinimumHeight(42)
            button.clicked.connect(lambda checked=False, value=action: self.media_action.emit(value))
            controls.addWidget(button)
        layout.addWidget(heading)
        layout.addSpacing(10)
        layout.addLayout(controls)
        layout.addStretch(1)


class ChatBoxApp(GlassWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Infinity AI")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self._island_width, self._island_height = 132, 34
        self._dwell = self._suppress_hover = None
        self._dialog_open = False
        self._sheet_width, self._sheet_height = 140, 6
        self.setMinimumSize(self._island_width, self._sheet_height)
        self._sizes = ((360, 170), (360, 196), (360, 420), (360, 160), (360, 184), (460, 460))
        self._presentation = "island"
        self._mode_index = 0
        self._is_tall = False
        self._leave_at = None
        self._weather_loading_city = None
        self._weather_cache = {}
        self.resize(self._island_width, self._island_height)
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
        self.panel = QWidget(self)
        self.panel.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.panel_effect = QGraphicsOpacityEffect(self.panel)
        self.panel_effect.setOpacity(0.0)
        self.panel.setGraphicsEffect(self.panel_effect)
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        panel_layout.setContentsMargins(14, 10, 14, 12)
        panel_layout.setSpacing(6)
        self.titlebar = TitleBar(self.panel)
        self.mode_stack = QStackedWidget(self.panel)
        self.btn_tall = self.titlebar.btn_tall
        self.btn_tall.clicked.connect(self._toggle_tall)
        self.standby_page = StandbyPage()
        self.weather_page = WeatherPage()
        self.timer_page = TimerPage()
        self.media_page = MediaPage()
        self.stopwatch_page = StopwatchPage()
        self.chat_page = QWidget()
        chat_layout = QVBoxLayout(self.chat_page)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.setSpacing(6)
        self.canvas = ChatCanvas(self)
        self.chip = AttachChip(self)
        self.input = InputBar(self)
        self.status = StatusLine(self)
        chat_layout.addWidget(self.canvas, 1)
        chat_layout.addWidget(self.chip, 0, Qt.AlignmentFlag.AlignLeft)
        self.pending = PendingPanel(self)
        self._queued, self._steering = [], []
        self._steer_lock = threading.Lock()
        self._failed = False
        self.pending.queue_clicked.connect(self._send)
        self.pending.steer_clicked.connect(self._steer)
        self.pending.remove_clicked.connect(self._remove_pending)
        chat_layout.addWidget(self.pending)
        chat_layout.addWidget(self.input)
        chat_layout.addWidget(self.status)
        self.pages = (
            self.standby_page,
            self.weather_page,
            self.timer_page,
            self.media_page,
            self.stopwatch_page,
            self.chat_page,
        )
        for page in self.pages:
            self.mode_stack.addWidget(page)
        panel_layout.addWidget(self.titlebar)
        panel_layout.addWidget(self.mode_stack, 1)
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
        self.canvas.forward_to = self.input.edit

        tb = self.titlebar
        tb.btn_prev.clicked.connect(lambda: self._set_mode(self._mode_index - 1))
        tb.btn_next.clicked.connect(lambda: self._set_mode(self._mode_index + 1))
        tb.btn_new.clicked.connect(self._new_chat)
        tb.btn_settings.clicked.connect(self._open_settings)
        tb.btn_pin.setChecked(True)
        tb.btn_pin.toggled.connect(self._toggle_topmost)
        tb.btn_min.clicked.connect(self._collapse)
        tb.btn_close.clicked.connect(self.close)
        self.input.send.clicked.connect(lambda: self._stop_generation() if self._busy else self._send())
        self.input.edit.submit.connect(self._send)
        self.input.edit.steer.connect(self._steer)
        self.input.edit.textChanged.connect(self._refresh_pending)
        self.input.voice.clicked.connect(self._toggle_voice_recording)
        self.input.attach.clicked.connect(self._pick_images)
        self.chip.removed.connect(lambda: self._start(["/remove_imgs"]))
        self._back_to_sheet = False
        self.timer_page.finished.connect(self._show_timer_alert)
        self.weather_page.refresh_requested.connect(lambda: self._load_weather(force=True))
        self.media_page.media_action.connect(self._send_media_key)

        self._motion = QParallelAnimationGroup(self)
        self._geometry_animation = QPropertyAnimation(self, b"geometry", self)
        self._geometry_animation.setDuration(420)
        spring = QEasingCurve(QEasingCurve.Type.OutBack)
        spring.setOvershoot(0.8)
        self._geometry_animation.setEasingCurve(spring)
        self._opacity_animation = QPropertyAnimation(self.panel_effect, b"opacity", self)
        self._opacity_animation.setDuration(220)
        self._opacity_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._motion.addAnimation(self._geometry_animation)
        self._motion.addAnimation(self._opacity_animation)
        self._motion.finished.connect(self._finish_presentation_transition)

        self._set_mode(0)
        self._reload()
        screen_rect = self._selected_screen_rect()
        self._apply_target_screen()
        self.setGeometry(
            screen_rect.x() + (screen_rect.width() - self._island_width) // 2,
            screen_rect.y() + 6,
            self._island_width,
            self._island_height,
        )
        self.panel.hide()
        self._standby_timer = QTimer(self)
        self._standby_timer.timeout.connect(self.standby_page.tick)
        self._standby_timer.start(1000)
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._tick)
        self._anim.start(50)
        self._pointer_timer = QTimer(self)
        self._pointer_timer.timeout.connect(self._check_hover)
        self._pointer_timer.start(80)

    def _edges_at(self, pos):
        return None, None

    def minimumSizeHint(self):
        return QSize(self._island_width, self._sheet_height)

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_target_screen()
        target = self._geometry_for(self._presentation)
        if self.geometry() != target:
            self.setGeometry(target)

    # ---------------- animation / status ----------------
    def _tick(self):
        if self.isMinimized() or not self.isVisible():
            return
        self._t += 0.05
        self.titlebar._t = self._t
        self.canvas._t = self._t
        self.status.set_tokens(history.tokens, backend.config.ctx_token, backend.config.buffer_token)
        if self._busy and self._t0 is not None:
            elapsed = time.monotonic() - self._t0
            self.status.set_state(f"{self._phase} {elapsed:.1f}s", self._phase_color, True, self._t)
        else:
            self.status._t = self._t
        if self._presentation != "expanded":
            self.update()
        else:
            self.titlebar.update()
            self.canvas.update()

    def _set_phase(self, phase, color):
        self._phase, self._phase_color = phase, color

    # ---------------- window controls ----------------
    def _selected_screen_rect(self, refresh=False):
        if not refresh and hasattr(self, "_screen_rect"):
            return self._screen_rect
        screens = QGuiApplication.screens()
        if not screens:
            raise RuntimeError("Infinity GUI cannot start because no display is available.")
        config = utils.load_config()
        try:
            monitor_number = int(config.get("primary_monitor", 1))
        except (TypeError, ValueError):
            monitor_number = 0

        target_bounds = None
        try:
            target_bounds = utils.windows_display_bounds(monitor_number)
        except ValueError as err:
            utils.log(line=f"{err} Using the primary display.", level="WARNING")

        if target_bounds is not None:
            target = QRect(*target_bounds)
            best_screen, best_overlap = None, 0
            for screen in screens:
                overlap = screen.geometry().intersected(target)
                area = max(0, overlap.width()) * max(0, overlap.height())
                if area > best_overlap:
                    best_screen, best_overlap = screen, area
            if best_screen is not None:
                self._target_qscreen = best_screen
                self._screen_rect = best_screen.geometry()
                return self._screen_rect
            utils.log(
                line=f"Could not match configured primary_monitor {monitor_number} to a Qt display; using the primary display.",
                level="WARNING",
            )
        elif os.name != "nt":
            selected_monitor = None
            try:
                with mss.MSS() as capture:
                    monitors = capture.monitors
                    if 1 <= monitor_number < len(monitors):
                        selected_monitor = monitors[monitor_number]
                    else:
                        utils.log(
                            line=f"Configured primary_monitor {monitor_number!r} is unavailable; expected a monitor number from 1 to {len(monitors) - 1}.",
                            level="WARNING",
                        )
            except (OSError, mss.exception.ScreenShotError) as err:
                utils.log(line=f"Could not enumerate monitors through MSS: {err}", level="WARNING")

            if selected_monitor is not None:
                target = QRectF(
                    selected_monitor["left"],
                    selected_monitor["top"],
                    selected_monitor["width"],
                    selected_monitor["height"],
                ).toRect()
                best_screen, best_overlap = None, 0
                for screen in screens:
                    logical = screen.geometry()
                    ratio = screen.devicePixelRatio()
                    physical = QRectF(
                        logical.x() * ratio,
                        logical.y() * ratio,
                        logical.width() * ratio,
                        logical.height() * ratio,
                    ).toRect()
                    overlap = physical.intersected(target)
                    area = max(0, overlap.width()) * max(0, overlap.height())
                    if area > best_overlap:
                        best_screen, best_overlap = screen, area
                if best_screen is not None:
                    self._target_qscreen = best_screen
                    self._screen_rect = best_screen.geometry()
                    return self._screen_rect
                utils.log(
                    line=f"Could not match configured primary_monitor {monitor_number} to a Qt display; using the primary display.",
                    level="WARNING",
                )
        primary = QGuiApplication.primaryScreen()
        self._target_qscreen = primary or screens[0]
        self._screen_rect = self._target_qscreen.geometry()
        return self._screen_rect

    def _apply_target_screen(self):
        screen = getattr(self, "_target_qscreen", None)
        if screen is None:
            return
        if self.windowHandle() is None:
            self.winId()
        handle = self.windowHandle()
        if handle is not None and handle.screen() != screen:
            handle.setScreen(screen)

    def _show_timer_alert(self):
        if self._presentation == "expanded":
            return  # the dial already says so
        # a minimized tab pops out for the alert, then tucks itself away again
        self._back_to_sheet = self._presentation == "sheet"
        self._transition("island")

    def _activity(self):
        """(label, right-hand value, pill width, colour) for the collapsed island."""
        if self._voice_recording:
            return "Recording", "", 220, C_WORK
        if time.monotonic() < self.timer_page.alert_until:
            return "Timer", "Time\u2019s up", 240, C_PENDING
        if self._busy:
            elapsed = f"{time.monotonic() - (self._t0 or time.monotonic()):.0f}s"
            label = "Calling Tools\u2026" if self._phase_color == C_TOOL else self._phase
            return label, elapsed, 260, self._phase_color
        if self.timer_page.timer.isActive():
            return "Timer", _time_text(math.ceil(self.timer_page.remaining)), 220, C_PENDING
        if self.stopwatch_page.timer.isActive():
            return "Stopwatch", self.stopwatch_page.display.text(), 230, C_INFO
        return "", " ".join(_clock_12h()), self._island_width, C_READY

    def _panel_size(self):
        width, height = self._sizes[self._mode_index]
        limit = self._selected_screen_rect().height() - 40
        if self._is_tall and self._mode_index == 5:
            height = int(limit * 0.75)
        return width, min(height, limit)

    def _geometry_for(self, presentation):
        screen = self._selected_screen_rect()
        if presentation == "sheet":
            x = screen.x() + (screen.width() - self._sheet_width) // 2
            return QRect(x, screen.y(), self._sheet_width, self._sheet_height)
        if presentation == "island":
            width, height = self._activity()[2], self._island_height
        else:
            width, height = self._panel_size()
        return QRect(screen.x() + (screen.width() - width) // 2, screen.y() + 6, width, height)

    def _place_panel(self):
        # the panel keeps its final size while the island morphs around it, so nothing reflows
        width, height = self._panel_size()
        self.panel.setGeometry((self.width() - width) // 2, 0, width, height)

    def resizeEvent(self, e):
        self._place_panel()

    def _transition(self, presentation):
        self._motion.stop()
        self._presentation = presentation
        if presentation != "island":
            self._back_to_sheet = False
        if presentation == "expanded":
            self._place_panel()
            self.panel_effect.setEnabled(True)
            self.panel.show()
        else:
            self.panel.hide()
            self.panel_effect.setOpacity(0.0)
        # no overshoot into the thin tab, or it would bounce off the bezel
        curve = QEasingCurve(QEasingCurve.Type.OutCubic if presentation == "sheet" else QEasingCurve.Type.OutBack)
        curve.setOvershoot(0.8)
        self._geometry_animation.setEasingCurve(curve)
        self._geometry_animation.setStartValue(self.geometry())
        self._geometry_animation.setEndValue(self._geometry_for(presentation))
        self._opacity_animation.setStartValue(self.panel_effect.opacity())
        self._opacity_animation.setEndValue(1.0 if presentation == "expanded" else 0.0)
        self._motion.start()
        self.update()

    def _finish_presentation_transition(self):
        # a live effect would nest painters and cost frames once fully opaque
        self.panel_effect.setEnabled(self._presentation != "expanded")

    def paintEvent(self, e):
        if self._presentation == "sheet" and self.height() <= self._island_height:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = min(self.height(), 12)
            p.setPen(QPen(QColor(255, 255, 255, 60), 1))
            p.setBrush(QColor("#000000"))
            # top corners sit above the window, so the tab is flush with the bezel
            p.drawRoundedRect(QRectF(0.5, -r, self.width() - 1, self.height() + r - 0.5), r, r)
            return
        super().paintEvent(e)
        if self._presentation != "island":
            return
        label, value, _, color = self._activity()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height()
        paint_orb(p, QPointF(19, h / 2), 7.0, self._t)
        f = QFont(self.font())
        f.setPointSizeF(9.4)
        p.setFont(f)
        fm = QFontMetrics(f)
        vw = fm.horizontalAdvance(value) + 2
        p.setPen(P.text_c)
        p.drawText(QRectF(self.width() - vw - 16, 0, vw, h), Qt.AlignmentFlag.AlignVCenter, value)
        room = self.width() - vw - 62
        if label and room > 20:
            p.setPen(P.text_c)
            p.drawText(QRectF(38, 0, room, h), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(label, Qt.TextElideMode.ElideLeft, room))

    def mousePressEvent(self, e):
        if self._presentation != "expanded" and e.button() == Qt.MouseButton.LeftButton:
            self._suppress_hover = False
            self._transition("expanded")

    def _collapse(self):
        self._suppress_hover, self._leave_at = True, None
        self._transition("sheet")

    def _must_stay_open(self):
        return bool(
            QApplication.activeModalWidget() or QApplication.activePopupWidget() or self._dialog_open
            or self._voice_recording
            or (self.isActiveWindow() and self.input.edit.hasFocus() and self.input.edit.toPlainText())
            or (self.isActiveWindow() and QApplication.focusWidget() in self.timer_page.fields)
        )

    def _check_hover(self):
        if not self.isVisible() or self.isMinimized() or self._motion.state() == QParallelAnimationGroup.State.Running:
            return
        inside = self.geometry().adjusted(-6, -8, 6, 6).contains(QCursor.pos())
        now = time.monotonic()
        if self._presentation == "sheet":
            # only the tab itself opens it, with no extra hover margin
            inside = self.geometry().contains(QCursor.pos())
        if self._back_to_sheet and now >= self.timer_page.alert_until:
            self._transition("sheet")
            return
        if self._presentation != "expanded":
            if not inside:
                self._dwell, self._suppress_hover = None, False
                if self._presentation == "island" and self.width() != self._activity()[2]:
                    self._transition("island")
            elif not self._suppress_hover:
                self._dwell = self._dwell or now
                if now - self._dwell >= 0.12:
                    self._dwell = self._leave_at = None
                    self._transition("expanded")
        elif inside or self._must_stay_open():
            self._leave_at = None
        elif self._leave_at is None:
            self._leave_at = now
        elif now - self._leave_at >= 0.6:
            self._leave_at = None
            self._transition("island")

    def _set_mode(self, index):
        index %= len(self.pages)
        self._mode_index = index
        for i, page in enumerate(self.pages):
            policy = page.sizePolicy().Policy.Preferred if i == index else page.sizePolicy().Policy.Ignored
            page.setSizePolicy(policy, policy)
        self.mode_stack.setCurrentIndex(index)
        self.titlebar.set_mode(("Standby", "Weather", "Timer", "Media", "Stopwatch", "Chat")[index])
        self.titlebar.btn_new.setVisible(index == 5)
        self.btn_tall.setVisible(index == 5)
        if self._presentation == "expanded":
            self._transition("expanded")
        if index == 1:
            self._load_weather()
        elif index == 5:
            self.input.edit.setFocus()

    def _toggle_tall(self):
        self._is_tall = not self._is_tall
        self.btn_tall.set_kind("collapse" if self._is_tall else "expand",
                               "Shorter chat" if self._is_tall else "Taller chat")
        self._transition("expanded")

    def _open_settings(self):
        if self._busy or self._voice_recording or self._voice_transcribing:
            return
        dialog = SettingsDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._selected_screen_rect(refresh=True)
            self._apply_target_screen()
            self._transition("expanded")
            if self._mode_index == 1:
                self._load_weather()

    def _toggle_topmost(self, on):
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, bool(on))
        self.show()

    def _send_media_key(self, action):
        if sys.platform != "win32":
            QMessageBox.warning(self, "Media Control Unavailable", "System media keys are supported on Windows only.")
            return
        import ctypes

        key_codes = {"previous": 0xB1, "play_pause": 0xB3, "next": 0xB0}
        key_code = key_codes.get(action)
        if key_code is None:
            return
        try:
            ctypes.windll.user32.keybd_event(key_code, 0, 0, 0)
            ctypes.windll.user32.keybd_event(key_code, 0, 0x0002, 0)
        except (AttributeError, OSError) as err:
            QMessageBox.warning(self, "Media Control Failed", f"Could not send the system media key:\n{err}")

    def _load_weather(self, force=False):
        city = str(utils.load_config().get("weather_city", "")).strip()
        if not city:
            self.weather_page.city.setText("Weather")
            self.weather_page.set_error("Set a Weather City in Settings.")
            return
        city_key = city.casefold()
        cached = self._weather_cache.get(city_key)
        if not force and cached and time.monotonic() - cached[0] < 600:
            self.weather_page.set_result(cached[1], cached[2])
            return
        if self._weather_loading_city == city_key:
            return
        self._weather_loading_city = city_key
        self.weather_page.set_loading(city)
        threading.Thread(target=self._weather_worker, args=(city, city_key), daemon=True).start()

    def _weather_worker(self, city, city_key=None):
        city_key = city_key or city.casefold()
        try:
            geocoding = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": city, "count": 1, "language": "en", "format": "json"},
                timeout=5,
            )
            geocoding.raise_for_status()
            locations = geocoding.json().get("results") or []
            if not locations:
                self.bridge.event.emit(
                    "weather_done",
                    {"requested_city": city_key, "city": city, "error": f"No location found for {city}."},
                )
                return
            location = locations[0]
            weather = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": location["latitude"],
                    "longitude": location["longitude"],
                    "current_weather": "true",
                },
                timeout=5,
            )
            weather.raise_for_status()
            current = weather.json()["current_weather"]
            detail = (
                f"{current['temperature']} °C\n"
                f"Wind {current['windspeed']} km/h"
            )
            place = location.get("name", city)
            self.bridge.event.emit(
                "weather_done",
                {"requested_city": city_key, "city": place, "detail": detail},
            )
        except (requests.RequestException, ValueError, KeyError, TypeError) as err:
            self.bridge.event.emit(
                "weather_done",
                {"requested_city": city_key, "city": city, "error": f"Weather request failed: {err}"},
            )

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
        self._dialog_open = True
        files, _ = QFileDialog.getOpenFileNames(
            self, "Attach images", "", "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp);;All files (*)")
        self._dialog_open = False
        if files:
            self._start([f'/image "{p}"' for p in files])

    def _refresh_attachments(self):
        pending = getattr(backend, "msg", "")
        n = 0
        if isinstance(pending, list):
            n = sum(1 for x in pending if isinstance(x, dict) and x.get("type") == "input_image")
        self.chip.set_count(n)

    # ---------------- history helpers ----------------
    def _reload(self):
        self.canvas.set_messages(history_to_items(history.history[1:]))

    def _add_prompt_to_history(self, prompt):
        pending = getattr(backend, "msg", "")
        # (/clear in main.py can leave a dict in backend.msg - only a list means real attachments)
        content = list(pending) if isinstance(pending, list) and pending else []
        content.append({"type": "input_text", "text": prompt})
        history.history.append({"type": "message", "role": "user", "content": content})
        history.run_tool_turns = 0
        backend.msg = ""

    # ---------------- sending ----------------
    def _send(self):
        if self._voice_recording or self._voice_transcribing:
            return
        prompt = self.input.edit.toPlainText().strip()
        if not prompt:
            return
        self.input.edit.clear()
        if self._busy:
            self._queued.append(prompt)
            self._refresh_pending()
            return
        self._dispatch(prompt)

    def _steer(self):
        prompt = self.input.edit.toPlainText().strip()
        # slash commands cannot be injected into a running reply, so they queue
        if not self._busy or prompt.startswith("/") or not prompt:
            self._send()
            return
        self.input.edit.clear()
        with self._steer_lock:
            self._steering.append(prompt)
        self._refresh_pending()

    def _remove_pending(self, kind, index):
        with self._steer_lock:
            items = self._steering if kind == "steer" else self._queued
            if index < len(items):
                items.pop(index)
        self._refresh_pending()

    def _refresh_pending(self):
        with self._steer_lock:
            steering = list(self._steering)
        can_act = self._busy and bool(self.input.edit.toPlainText().strip())
        self.pending.refresh(steering, list(self._queued), can_act)

    def _inject_steering(self, stop_event):
        """Worker thread: hand steering messages to the model before its next request."""
        with self._steer_lock:
            if stop_event.is_set():
                return
            texts, self._steering[:] = list(self._steering), []
        for text in texts:
            history.history.append({"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]})
        if texts:
            history.run_tool_turns = 0
            utils.save_history(history.history)
            self.bridge.event.emit("steered", texts)

    def _continue_pending(self):
        """After a run: send what is left, or hand it back if the run was stopped."""
        with self._steer_lock:
            # steering that never met a tool step goes first, as a normal message
            waiting, self._steering[:] = self._steering + self._queued, []
        self._queued = []
        if waiting and (self._stop_event.is_set() or self._failed):
            typed = self.input.edit.toPlainText().strip()
            self.input.edit.setPlainText("\n".join(waiting + ([typed] if typed else [])))
        elif waiting:
            self._queued = waiting[1:]
            self._dispatch(waiting[0])
        self._refresh_pending()

    def _dispatch(self, prompt):
        if prompt.lower() in ("/exit", "/bye"):
            self.close()
            return
        self._start([prompt])

    def _new_chat(self):
        if self._busy or self._voice_recording or self._voice_transcribing:
            return
        answer = QMessageBox.question(
            self,
            "Clear chat",
            "Clear the current conversation and start fresh?",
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
            self.input.send.setEnabled(True)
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
            self.input.send.setEnabled(True)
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
        self._failed = False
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
        if not self._busy:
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
                payload = {"session_id": history.session_id, "prompt": prompt}
                backend.run_lifecycle_hooks("before_run", payload)
                try:
                    self._process_prompt(prompt, stop_event)
                except Exception:
                    try:
                        backend.run_lifecycle_hooks("after_run", payload)
                    except Exception as hook_error:
                        utils.log(
                            f"After-run hook failed: {type(hook_error).__name__}: {hook_error}",
                            level="ERROR",
                        )
                    raise
                backend.run_lifecycle_hooks("after_run", payload)
        except Exception as err:
            utils.log(
                f"Chat request failed: {type(err).__name__}: {err}",
                level="ERROR",
            )
            emit("error", str(err) or type(err).__name__)
            emit("failed", None)
        finally:
            emit("done", None)

    def _process_prompt(self, prompt, stop_event):
        emit = self.bridge.event.emit
        def request_permission(name, args):
            response_ready = threading.Event()
            response = {"approved": False}

            def complete(approved):
                response["approved"] = bool(approved)
                response_ready.set()

            emit("permission_required", {"name": name, "args": args, "complete": complete})
            while not response_ready.wait(0.1):
                if stop_event.is_set():
                    return False
            return response["approved"]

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
            last_emit = thought_at = 0.0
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
                thought = update.get("reasoning")
                if thought and time.monotonic() - thought_at >= 0.05:
                    emit("reasoning", _tail(thought))
                    thought_at = time.monotonic()
                if update.get("tool_preview"):
                    key, tool_name, args = update["tool_preview"]
                    emit("tool_delta", (key, f"{tool_name}({_short(args)})"))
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
                    history.history.append({
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": last}],
                    })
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
                self._inject_steering(stop_event)
                continue
            errors = 0
            names = [f"{v.get('name', '?')}({_short(v.get('arguments_str', ''))})" for v in tool_dict.values()]
            emit("tools_start", names)
            execute_tools(tool_dict, permission_callback=request_permission)
            outputs = {h.get("call_id"): content_text(h.get("output")) if isinstance(h.get("output"), list)
                       else str(h.get("output")) for h in history.history[-60:]
                       if h.get("type") == "function_call_output"}
            emit("tools_done", [_short(outputs.get(k, ""), 70) for k in tool_dict])
            self._inject_steering(stop_event)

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
            self._set_phase("Running tool\u2026", C_TOOL)
            c.add_tools(value)
        elif name == "tools_done":
            c.finish_tools(value)
        elif name == "permission_required":
            preview = json.dumps(value["args"], ensure_ascii=False, indent=2)
            if len(preview) > 2400:
                preview = preview[:2397] + "..."
            answer = QMessageBox.question(
                self,
                "Confirm tool action",
                f"Allow {value['name']} with these arguments?\n\n{preview}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            value["complete"](answer == QMessageBox.StandardButton.Yes)
        elif name == "steered":
            for text in value:
                c.add_message("user", text)
            self._refresh_pending()
        elif name == "failed":
            self._failed = True
        elif name == "generation_done":
            self._generating = False
        elif name == "reasoning":
            self._set_phase("Thinking\u2026", C_THINK)
            c.reason(value)
        elif name == "tool_delta":
            self._set_phase("Calling Tool\u2026", C_TOOL)
            c.preview_tool(*value)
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
        elif name == "weather_done":
            city_key = value.get("requested_city", "").casefold()
            if self._weather_loading_city == city_key:
                self._weather_loading_city = None
            if not value.get("error"):
                self._weather_cache[city_key] = (
                    time.monotonic(),
                    value["city"],
                    value["detail"],
                )
            configured_city = str(utils.load_config().get("weather_city", "")).strip().casefold()
            if configured_city != city_key:
                return
            if value.get("error"):
                self.weather_page.set_error(value["error"])
            else:
                self.weather_page.set_result(value["city"], value["detail"])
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
            # deferred so this event finishes before the next run starts
            QTimer.singleShot(0, self._continue_pending)

    def closeEvent(self, e):
        self._stop_event.set()
        if self._voice_path:
            path, self._voice_path = self._voice_path, None
            self._audio_recorder.stop()
            self._remove_voice_file(path)
        super().closeEvent(e)


# ======================================================================================
#  ENTRY POINT
# ======================================================================================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    base = QFont()
    base.setFamilies(["Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue", "Arial"])
    base.setPointSizeF(10.0)
    app.setFont(base)
    set_theme(True)
    window = ChatBoxApp()
    window.input.edit.restyle()
    window.show()
    sys.exit(app.exec())