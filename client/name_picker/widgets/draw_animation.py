# -*- coding: utf-8 -*-
"""主窗口抽取用的“抽卡翻牌”动画。

只负责绘制与时间进度，由 ``NamePickerUI`` 的定时器驱动并在结束后移除；
不会修改抽取结果，也不会在桌宠快捷抽取时创建。动画分三阶段：
1. 蓄力/洗牌：深色卡背、星光、金色流光和轻微上下浮动；
2. 翻牌：卡片沿水平轴翻转，依次揭晓每一位结果；
3. 揭晓：星光从卡片周围散开，随后淡出并露出主结果区。
"""
import math
import random
import time

from PyQt5.QtCore import QEvent, QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter,
    QPainterPath, QPen, QRadialGradient,
)
from PyQt5.QtWidgets import QWidget

DRAW_ANIMATION_DURATION = 2.2
FLIP_START = 0.70
FLIP_DURATION = 0.42
FLIP_STAGGER = 0.055
FADE_START = 1.95
MAX_VISIBLE_CARDS = 6
CARD_ASPECT = 0.68


def _clamp(value, low=0.0, high=1.0):
    return low if value < low else high if value > high else value


def _ease_out_cubic(value):
    value = _clamp(value)
    return 1.0 - (1.0 - value) ** 3


def _make_font(pixel_size, bold=False):
    font = QFont("Microsoft YaHei")
    font.setPixelSize(max(1, int(pixel_size)))
    font.setBold(bool(bold))
    return font


class CardDrawAnimation(QWidget):
    """覆盖在 QTextEdit 结果区上方的一层抽卡翻牌动画。"""

    def __init__(self, parent, names, started_at=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

        names = [str(name) for name in (names or []) if str(name).strip()]
        if not names:
            names = ["？"]
        self._names = names
        # 一次抽到很多人时只展示前 5 张和一张汇总卡，完整名单在动画结束后由结果区显示
        if len(names) > MAX_VISIBLE_CARDS:
            self._display_names = names[:MAX_VISIBLE_CARDS - 1] + [
                f"+{len(names) - (MAX_VISIBLE_CARDS - 1)} 位"
            ]
            self._summary_index = len(self._display_names) - 1
        else:
            self._display_names = list(names)
            self._summary_index = -1
        self._started = time.monotonic() if started_at is None else float(started_at)

        rng = random.Random(20240601)
        self._stars = [
            (
                rng.random(), rng.random(), rng.uniform(0.5, 1.5),
                rng.uniform(0.0, math.pi * 2), rng.uniform(0.8, 2.0),
            )
            for _ in range(30)
        ]
        sparkle_colors = ("#ffe08a", "#8fe9ff", "#ff9ec4", "#ffffff", "#ffd166")
        self._bursts = []
        for _ in range(len(self._display_names)):
            items = []
            for _ in range(9):
                items.append((
                    rng.uniform(0.0, math.pi * 2),   # 方向
                    rng.uniform(0.45, 1.15),          # 扩散距离系数
                    rng.uniform(0.0, 0.12),           # 启动延迟
                    rng.uniform(2.6, 5.8),            # 星光大小
                    rng.choice(sparkle_colors),
                    rng.uniform(0.0, 360.0),          # 初始旋转
                    rng.uniform(-260.0, 260.0),       # 旋转速度（度/秒）
                ))
            self._bursts.append(items)

        parent.installEventFilter(self)
        self.sync_geometry()

    # ---------- 生命周期 ----------
    def start(self):
        self._started = time.monotonic()
        self.sync_geometry()
        self.show()
        self.raise_()
        self.update()

    def elapsed(self, now=None):
        now = time.monotonic() if now is None else now
        return max(0.0, now - self._started)

    def is_finished(self, now=None):
        return self.elapsed(now) >= DRAW_ANIMATION_DURATION

    def sync_geometry(self):
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Resize:
            self.sync_geometry()
        return super().eventFilter(obj, event)

    # ---------- 绘制 ----------
    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            self._paint(painter)
        finally:
            painter.end()

    def _paint(self, painter):
        width, height = float(self.width()), float(self.height())
        if width < 24 or height < 24:
            return
        elapsed = self.elapsed()

        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        panel = QRectF(2.5, 2.5, width - 5.0, height - 5.0)
        radius = min(12.0, max(5.0, height * 0.09))
        clip_path = QPainterPath()
        clip_path.addRoundedRect(panel, radius, radius)

        # 最后一小段整体淡出，露出下方的正式结果区
        fade = self._fade_opacity(elapsed)
        if fade < 1.0:
            painter.setOpacity(fade)

        painter.save()
        painter.setClipPath(clip_path)

        background = QLinearGradient(panel.topLeft(), panel.bottomRight())
        background.setColorAt(0.0, QColor("#08172f"))
        background.setColorAt(0.5, QColor("#102b52"))
        background.setColorAt(1.0, QColor("#1a3f6e"))
        painter.fillRect(panel, QBrush(background))

        # 卡片后方缓慢呼吸的蓝色光晕
        pulse = 0.5 + 0.5 * math.sin(elapsed * 4.2)
        glow = QRadialGradient(panel.center(), max(panel.width(), panel.height()) * 0.62)
        glow.setColorAt(0.0, QColor(70, 155, 255, int(46 + 26 * pulse)))
        glow.setColorAt(0.55, QColor(42, 108, 215, 20))
        glow.setColorAt(1.0, QColor(20, 50, 110, 0))
        painter.fillRect(panel, QBrush(glow))

        # 星点背景
        for u, v, phase, speed, size in self._stars:
            alpha = 28 + int(42 * (0.5 + 0.5 * math.sin(elapsed * 2.4 * speed + phase)))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 238, 195, alpha))
            painter.drawEllipse(QPointF(u * width, v * height), size * 0.7, size * 0.7)

        # 蓄力阶段横扫整块面板的金色流光
        if elapsed < FLIP_START + 0.28:
            sweep = _clamp(elapsed / (FLIP_START + 0.28))
            sweep_x = panel.left() - panel.width() * 0.28 + panel.width() * 1.56 * sweep
            band_width = max(36.0, panel.width() * 0.10)
            sheen = QLinearGradient(sweep_x - band_width, 0.0, sweep_x + band_width, 0.0)
            sheen.setColorAt(0.0, QColor(255, 234, 170, 0))
            sheen.setColorAt(0.5, QColor(255, 234, 170, 44))
            sheen.setColorAt(1.0, QColor(255, 234, 170, 0))
            painter.fillRect(panel, QBrush(sheen))

        last_flip_end = self._last_flip_end()
        self._paint_header(painter, width, height, elapsed, last_flip_end)

        card_rects = self._card_rects(width, height)
        for index, rect in enumerate(card_rects):
            self._paint_card(painter, rect, index, elapsed)
        for index, rect in enumerate(card_rects):
            self._paint_card_burst(painter, rect, index, elapsed)

        painter.restore()
        painter.setClipping(False)
        painter.setOpacity(fade)

        # 面板描边（不参与内部裁剪，保证圆角边缘干净）
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 222, 150, 105), 1.0))
        painter.drawRoundedRect(panel.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    def _last_flip_end(self):
        return (
            FLIP_START
            + (len(self._display_names) - 1) * FLIP_STAGGER
            + FLIP_DURATION
        )

    @staticmethod
    def _fade_opacity(elapsed):
        if elapsed <= FADE_START:
            return 1.0
        return max(
            0.0,
            1.0 - _clamp((elapsed - FADE_START) / (DRAW_ANIMATION_DURATION - FADE_START)),
        )

    def _paint_header(self, painter, width, height, elapsed, last_flip_end):
        if height < 92:
            return
        if elapsed >= last_flip_end - 0.02:
            text = "★  恭喜揭晓  ★"
        elif elapsed >= FLIP_START:
            text = "★  揭晓时刻  ★"
        else:
            text = "★  幸运抽卡  ★"
        painter.setFont(_make_font(13 if height >= 140 else 11, True))
        painter.setPen(QColor(255, 226, 156, 238))
        painter.drawText(QRectF(0.0, 5.0, width, 19.0), Qt.AlignCenter, text)

    def _card_rects(self, width, height):
        count = len(self._display_names)
        if count <= 0:
            return []
        top_area = 25.0 if height >= 105 else 6.0
        bottom_pad = 7.0
        available_h = max(20.0, height - top_area - bottom_pad)
        gap = max(5.0, min(16.0, width * 0.018))
        side = max(12.0, min(26.0, width * 0.045))
        max_card_w = (width - 2.0 * side - gap * (count - 1)) / count
        if max_card_w <= 4.0:
            max_card_w = max(8.0, (width - gap * (count - 1) - 4.0) / count)
        card_h = min(available_h, max_card_w / CARD_ASPECT)
        card_w = card_h * CARD_ASPECT
        total_w = card_w * count + gap * (count - 1)
        start_x = (width - total_w) / 2.0
        top_y = top_area + (available_h - card_h) / 2.0
        return [
            QRectF(start_x + i * (card_w + gap), top_y, card_w, card_h)
            for i in range(count)
        ]

    def _paint_card(self, painter, rect, index, elapsed):
        flip_start = FLIP_START + index * FLIP_STAGGER
        flip_progress = _clamp((elapsed - flip_start) / FLIP_DURATION)
        flip_scale = abs(math.cos(math.pi * flip_progress)) if 0.0 < flip_progress < 1.0 else 1.0
        flip_scale = max(0.025, flip_scale)

        intro_progress = _ease_out_cubic(_clamp(elapsed / 0.32))
        intro_scale = 0.80 + 0.20 * intro_progress

        # 翻牌前卡片轻轻浮动；翻牌时略向上抬起，增强“拿起卡”的感觉
        if flip_progress < 1.0 and elapsed < flip_start:
            bob = math.sin(elapsed * 7.5 + index * 0.62) * 2.2
        else:
            bob = 0.0
        lift = -5.5 * math.sin(math.pi * flip_progress) if 0.0 < flip_progress < 1.0 else 0.0

        center = rect.center() + QPointF(0.0, bob + lift)
        local_rect = QRectF(-rect.width() / 2.0, -rect.height() / 2.0, rect.width(), rect.height())
        radius = max(3.0, rect.width() * 0.085)

        painter.save()
        painter.setOpacity(self._fade_opacity(elapsed) * _clamp(elapsed / 0.16))
        painter.translate(center)
        painter.scale(intro_scale * flip_scale, intro_scale)

        self._paint_shadow(painter, local_rect, radius)
        if flip_progress >= 0.5:
            self._paint_front(painter, local_rect, radius, index)
        else:
            self._paint_back(painter, local_rect, radius, elapsed)
        painter.restore()

    @staticmethod
    def _paint_shadow(painter, rect, radius):
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 80))
        path = QPainterPath()
        shadow = rect.translated(0.0, max(2.5, rect.width() * 0.06))
        path.addRoundedRect(shadow, radius, radius)
        painter.drawPath(path)
        painter.restore()

    def _paint_back(self, painter, rect, radius, elapsed):
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.setClipPath(clip)

        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, QColor("#0d1b3a"))
        gradient.setColorAt(0.5, QColor("#1b4a86"))
        gradient.setColorAt(1.0, QColor("#102b55"))
        painter.fillRect(rect, QBrush(gradient))

        # 斜向暗纹
        painter.setPen(QPen(QColor(255, 214, 132, 20), 1.0))
        step = max(7.0, rect.width() * 0.22)
        x = -rect.height()
        limit = rect.width() + rect.height()
        while x < limit:
            painter.drawLine(QPointF(x, rect.bottom()), QPointF(x + rect.height(), rect.top()))
            x += step

        center = rect.center()
        glow = QRadialGradient(center, max(rect.width(), rect.height()) * 0.48)
        glow.setColorAt(0.0, QColor(86, 164, 255, 100))
        glow.setColorAt(1.0, QColor(86, 164, 255, 0))
        painter.fillRect(rect, QBrush(glow))

        inner_pen = max(1.0, rect.width() * 0.016)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(246, 205, 117, 190), inner_pen))
        painter.drawRoundedRect(
            rect.adjusted(3.2, 3.2, -3.2, -3.2),
            max(2.0, radius * 0.8), max(2.0, radius * 0.8),
        )
        painter.setPen(QPen(QColor(255, 235, 185, 58), 1.0))
        painter.drawRoundedRect(
            rect.adjusted(6.2, 6.2, -6.2, -6.2),
            max(1.5, radius * 0.55), max(1.5, radius * 0.55),
        )

        # 中央问号徽章
        badge = max(8.0, min(rect.width(), rect.height()) * 0.21)
        badge_glow = QRadialGradient(center, badge * 1.35)
        badge_glow.setColorAt(0.0, QColor(255, 221, 139, 210))
        badge_glow.setColorAt(0.72, QColor(234, 176, 85, 150))
        badge_glow.setColorAt(1.0, QColor(234, 176, 85, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(badge_glow))
        painter.drawEllipse(center, badge * 1.22, badge * 1.22)
        painter.setBrush(QColor(9, 29, 60, 236))
        painter.drawEllipse(center, badge, badge)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(248, 208, 121, 210), max(1.0, rect.width() * 0.012)))
        painter.drawEllipse(center, badge, badge)

        painter.setFont(_make_font(max(8, badge * 1.18), True))
        painter.setPen(QColor("#f8d47e"))
        painter.drawText(
            QRectF(center.x() - badge, center.y() - badge, badge * 2.0, badge * 2.0),
            Qt.AlignCenter, "?",
        )

        self._paint_card_ornaments(painter, rect, elapsed)
        painter.restore()

    def _paint_card_ornaments(self, painter, rect, elapsed, front=False):
        if rect.height() < 66.0:
            return
        color = QColor(35, 76, 128, 185) if front else QColor(248, 214, 137, 200)
        painter.setPen(color)
        painter.setFont(_make_font(max(7, min(10.0, rect.width() * 0.10)), True))
        painter.drawText(
            QRectF(rect.left(), rect.top() + rect.height() * 0.09, rect.width(), 13.0),
            Qt.AlignCenter, "LUCKY",
        )
        # 底部的三颗小星，像卡牌边框上的装饰
        star_y = rect.bottom() - rect.height() * 0.10
        for offset_x, scale in ((-0.18, 0.72), (0.0, 1.0), (0.18, 0.72)):
            self._draw_sparkle(
                painter,
                QPointF(rect.center().x() + rect.width() * offset_x, star_y),
                max(2.2, rect.width() * 0.035) * scale,
                color,
            )

    def _paint_front(self, painter, rect, radius, index):
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.setClipPath(clip)

        is_summary = index == self._summary_index
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if is_summary:
            gradient.setColorAt(0.0, QColor("#fff3c9"))
            gradient.setColorAt(0.5, QColor("#ffe09a"))
            gradient.setColorAt(1.0, QColor("#f3b957"))
        else:
            gradient.setColorAt(0.0, QColor("#fffdf8"))
            gradient.setColorAt(0.5, QColor("#fff1d7"))
            gradient.setColorAt(1.0, QColor("#dcecff"))
        painter.fillRect(rect, QBrush(gradient))

        # 柔光高光
        highlight = QRadialGradient(
            QPointF(rect.left() + rect.width() * 0.3, rect.top() + rect.height() * 0.22),
            max(rect.width(), rect.height()) * 0.65,
        )
        highlight.setColorAt(0.0, QColor(255, 255, 255, 150))
        highlight.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(rect, QBrush(highlight))

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(35, 86, 150, 125), max(1.0, rect.width() * 0.012)))
        painter.drawRoundedRect(
            rect.adjusted(3.2, 3.2, -3.2, -3.2),
            max(2.0, radius * 0.8), max(2.0, radius * 0.8),
        )
        self._paint_card_ornaments(painter, rect, 0.0, front=True)

        text = self._display_names[index]
        max_text_width = max(10.0, rect.width() - max(9.0, rect.width() * 0.17))
        font_size = max(9, int(min(rect.height() * 0.29, rect.width() * 0.45)))
        while font_size > 8:
            font = _make_font(font_size, True)
            metrics = QFontMetricsF(font)
            if metrics.horizontalAdvance(text) <= max_text_width:
                break
            font_size -= 1
        font = _make_font(font_size, True)
        metrics = QFontMetricsF(font)
        shown = metrics.elidedText(text, Qt.ElideMiddle, max_text_width)
        text_rect = QRectF(
            rect.left() + (rect.width() - max_text_width) / 2.0,
            rect.center().y() - rect.height() * 0.18,
            max_text_width,
            rect.height() * 0.36,
        )
        painter.setFont(font)
        painter.setPen(QColor("#7a4a10") if is_summary else QColor("#12365f"))
        painter.drawText(text_rect, Qt.AlignCenter, shown)

        painter.restore()

        # 外框在裁剪外再画一次，边缘更锐利
        painter.save()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(
            QColor("#f4cc79") if not is_summary else QColor("#f6d68a"),
            max(1.4, rect.width() * 0.022),
        ))
        painter.drawRoundedRect(rect.adjusted(0.75, 0.75, -0.75, -0.75), radius, radius)
        painter.restore()

    def _paint_card_burst(self, painter, rect, index, elapsed):
        flip_end = FLIP_START + index * FLIP_STAGGER + FLIP_DURATION
        if elapsed <= flip_end:
            return
        for angle, distance_factor, delay, size, color, rotation, spin in self._bursts[index]:
            progress = (elapsed - flip_end - delay) / 0.85
            if progress <= 0.0 or progress >= 1.0:
                continue
            eased = _ease_out_cubic(progress)
            distance = rect.width() * (0.26 + distance_factor * eased)
            x = rect.center().x() + math.cos(angle) * distance
            y = rect.center().y() + math.sin(angle) * distance * 0.92 + 10.0 * progress * progress
            col = QColor(color)
            col.setAlpha(int(245 * (1.0 - progress) ** 0.75))
            self._draw_sparkle(
                painter, QPointF(x, y), size * (0.55 + 0.65 * eased), col,
                rotation + spin * progress,
            )

    @staticmethod
    def _draw_sparkle(painter, center, size, color, rotation=0.0):
        painter.save()
        painter.translate(center)
        painter.rotate(rotation)
        path = QPainterPath()
        path.moveTo(0.0, -size)
        for i in range(1, 8):
            angle = i * math.pi / 4.0
            radius = size if i % 2 == 0 else size * 0.30
            path.lineTo(math.sin(angle) * radius, -math.cos(angle) * radius)
        path.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPath(path)
        painter.restore()
