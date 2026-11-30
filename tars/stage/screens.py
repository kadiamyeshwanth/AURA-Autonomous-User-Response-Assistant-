"""The four slab displays, drawn with QPainter into one texture atlas.

TARS has no face: its small monochrome readouts are where state shows.
Each slab gets a 120x192 column of a 480x192 image. Content is chosen by
the assistant state: telemetry and the personality readout when idle, the
microphone level while listening, a ticking scan while thinking, the voice
waveform plus a ticker of the reply while speaking.
"""
from __future__ import annotations

import math
import random
import time
from collections import deque

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

COLS, COL_W, H = 4, 120, 192
W = COLS * COL_W

_INK = QColor(214, 228, 236)
_DIM = QColor(120, 138, 150)
_TINT = {
    "error": QColor(255, 150, 110),
    "success": QColor(190, 255, 210),
    "listening": QColor(190, 236, 255),
}


class ScreenPainter:
    def __init__(self) -> None:
        self.image = QImage(W, H, QImage.Format.Format_RGBA8888)
        self.image.fill(QColor(0, 0, 0, 255))
        self._voice = deque([0.0] * 96, maxlen=96)
        self._mic = deque([0.0] * 48, maxlen=48)
        self._rng = random.Random(7)
        self._telemetry = [self._rng.randrange(1000, 9999) for _ in range(10)]
        self._last_tele = 0.0
        self.caption = ""            # the current reply, shown as a ticker while speaking
        self.readout: list[str] = []  # personality lines for the idle screen
        self._font = QFont("Consolas", 11)
        self._font.setStyleHint(QFont.StyleHint.Monospace)
        self._small = QFont("Consolas", 8)
        self._small.setStyleHint(QFont.StyleHint.Monospace)
        self._big = QFont("Consolas", 22, QFont.Weight.Bold)
        self._caption_t0 = time.monotonic()

    def set_caption(self, text: str) -> None:
        if text != self.caption:
            self.caption = text
            self._caption_t0 = time.monotonic()

    def paint(self, mode: str, voice: float, mic: float, t: float) -> QImage:
        self._voice.append(voice)
        self._mic.append(mic)
        img = self.image
        img.fill(QColor(2, 3, 4, 255))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        ink = _TINT.get(mode, _INK)
        getattr(self, f"_paint_{mode}", self._paint_idle)(p, ink, t)
        p.end()
        return img

    # ---- helpers -----------------------------------------------------------

    @staticmethod
    def _col(i: int) -> QRectF:
        return QRectF(i * COL_W + 8, 8, COL_W - 16, H - 16)

    def _header(self, p: QPainter, text: str, ink: QColor) -> None:
        p.setFont(self._small)
        p.setPen(_DIM)
        for i in range(COLS):
            r = self._col(i)
            p.drawText(QRectF(r.left(), r.top(), r.width(), 14), Qt.AlignmentFlag.AlignLeft, f"{text}")
            p.drawText(QRectF(r.left(), r.top(), r.width(), 14), Qt.AlignmentFlag.AlignRight, f"0{i + 1}")
        p.setPen(QPen(ink, 1))

    # ---- modes -------------------------------------------------------------

    def _paint_idle(self, p: QPainter, ink: QColor, t: float) -> None:
        self._header(p, "STBY", ink)
        if t - self._last_tele > 0.8:
            self._last_tele = t
            self._telemetry = self._telemetry[1:] + [self._rng.randrange(1000, 9999)]
        r0 = self._col(0)
        p.setPen(ink)
        p.setFont(self._big)
        p.drawText(QRectF(r0.left(), r0.top() + 30, r0.width(), 40), Qt.AlignmentFlag.AlignLeft, "TARS")
        p.setFont(self._small)
        p.drawText(QRectF(r0.left(), r0.top() + 72, r0.width(), 14), Qt.AlignmentFlag.AlignLeft, "TARS CORE")
        p.drawText(QRectF(r0.left(), r0.top() + 86, r0.width(), 14), Qt.AlignmentFlag.AlignLeft, "ONLINE")
        r1 = self._col(1)
        p.setFont(self._font)
        p.drawText(QRectF(r1.left(), r1.top() + 30, r1.width(), 20), Qt.AlignmentFlag.AlignLeft,
                   time.strftime("%H:%M"))
        p.setFont(self._small)
        p.drawText(QRectF(r1.left(), r1.top() + 52, r1.width(), 14), Qt.AlignmentFlag.AlignLeft,
                   time.strftime("%d %b").upper())
        r2 = self._col(2)
        for k, line in enumerate(self.readout[:6]):
            p.drawText(QRectF(r2.left(), r2.top() + 26 + k * 15, r2.width(), 14), Qt.AlignmentFlag.AlignLeft, line)
        r3 = self._col(3)
        p.setPen(_DIM)
        for k, v in enumerate(self._telemetry):
            p.drawText(QRectF(r3.left(), r3.top() + 22 + k * 14, r3.width(), 14), Qt.AlignmentFlag.AlignLeft,
                       f"{k:02d} {v:04d}")
        # A slow heartbeat bar along the bottom of every screen.
        beat = (math.sin(t * 1.3) + 1) / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ink.red(), ink.green(), ink.blue(), int(60 + 120 * beat)))
        for i in range(COLS):
            r = self._col(i)
            p.drawRect(QRectF(r.left(), r.bottom() - 4, r.width() * (0.3 + 0.7 * beat), 3))

    def _paint_listening(self, p: QPainter, ink: QColor, t: float) -> None:
        self._header(p, "RECV", ink)
        p.setPen(Qt.PenStyle.NoPen)
        levels = list(self._mic)
        bar_w = (W - 16) / len(levels)
        for k, lv in enumerate(levels):
            h = 6 + min(1.0, lv * 1.6) * (H - 60)
            x = 8 + k * bar_w
            if int(x) % COL_W > COL_W - 10:
                continue
            p.setBrush(QColor(ink.red(), ink.green(), ink.blue(), 90 + int(165 * min(1.0, lv * 2))))
            p.drawRect(QRectF(x, H / 2 + 8 - h / 2, bar_w * 0.6, h))
        self._footer(p, ink, "LISTENING")

    def _paint_thinking(self, p: QPainter, ink: QColor, t: float) -> None:
        self._header(p, "PROC", ink)
        p.setFont(self._small)
        for i in range(COLS):
            r = self._col(i)
            for row in range(9):
                if self._rng.random() < 0.35:
                    continue
                p.setPen(_DIM if self._rng.random() < 0.7 else ink)
                p.drawText(QRectF(r.left(), r.top() + 22 + row * 15, r.width(), 14), Qt.AlignmentFlag.AlignLeft,
                           "".join(self._rng.choice("0123456789ABCDEF") for _ in range(8)))
        sweep = (t * 0.9) % 1.0
        p.setPen(QPen(ink, 2))
        x = 8 + sweep * (W - 16)
        p.drawLine(int(x), 24, int(x), H - 26)
        self._footer(p, ink, "PROCESSING")

    def _paint_executing(self, p: QPainter, ink: QColor, t: float) -> None:
        self._header(p, "EXEC", ink)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(COLS):
            r = self._col(i)
            for row in range(5):
                frac = (math.sin(t * (1.3 + row * 0.4) + i + row) + 1) / 2
                y = r.top() + 30 + row * 24
                p.setBrush(QColor(60, 70, 78))
                p.drawRect(QRectF(r.left(), y, r.width(), 8))
                p.setBrush(ink)
                p.drawRect(QRectF(r.left(), y, r.width() * frac, 8))
        self._footer(p, ink, "EXECUTING")

    def _paint_speaking(self, p: QPainter, ink: QColor, t: float) -> None:
        self._header(p, "XMIT", ink)
        pts = list(self._voice)
        mid = H / 2 - 6
        p.setPen(QPen(ink, 2))
        prev = None
        for k, lv in enumerate(pts):
            x = 8 + k * (W - 16) / (len(pts) - 1)
            y = mid + math.sin(k * 0.9 + t * 14) * lv * 46
            if prev is not None and int(x) % COL_W > 8:
                p.drawLine(int(prev[0]), int(prev[1]), int(x), int(y))
            prev = (x, y)
        # Reply ticker across all four screens.
        if self.caption:
            p.setFont(self._font)
            p.setPen(ink)
            text = "   " + self.caption.upper() + "   "
            width = p.fontMetrics().horizontalAdvance(text)
            offset = ((time.monotonic() - self._caption_t0) * 70) % max(1, width)
            y = H - 40
            x = W - offset
            while x > -width:
                p.drawText(int(x), int(y), text)
                x -= width

    def _paint_success(self, p: QPainter, ink: QColor, t: float) -> None:
        self._header(p, "DONE", ink)
        p.setFont(self._big)
        p.setPen(ink)
        for i, ch in enumerate("DONE"):
            p.drawText(self._col(i), Qt.AlignmentFlag.AlignCenter, ch)

    def _paint_error(self, p: QPainter, ink: QColor, t: float) -> None:
        self._header(p, "FAULT", ink)
        if int(t * 3) % 2 == 0:
            p.setFont(self._big)
            p.setPen(ink)
            for i, ch in enumerate("ERR!"):
                p.drawText(self._col(i), Qt.AlignmentFlag.AlignCenter, ch)

    def _footer(self, p: QPainter, ink: QColor, text: str) -> None:
        p.setFont(self._small)
        p.setPen(ink)
        for i in range(COLS):
            r = self._col(i)
            p.drawText(QRectF(r.left(), r.bottom() - 14, r.width(), 14), Qt.AlignmentFlag.AlignLeft, text)
