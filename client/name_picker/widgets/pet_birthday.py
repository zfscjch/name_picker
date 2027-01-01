# -*- coding: utf-8 -*-
"""桌宠“庆祝生日”特效：彩带、气球、彩旗、蜡烛蛋糕和烛光。

特效完全用 QPainter 绘制，不依赖图片资源或表情字体：
- ``paint_backdrop`` 在桌宠帧之前绘制（气球、彩旗位于桌宠身后）；
- ``paint`` 在桌宠帧之后绘制（彩带、蛋糕覆盖在桌宠前面）；
- 持续 ``DURATION`` 秒，最后 0.9 秒淡出；触发与计时由 FishPet 管理。
"""
import math
import random
import time

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen,
    QRadialGradient,
)

BIRTHDAY_DURATION = 6.5
_CONFETTI_COLORS = (
    "#ff6f91", "#ffd166", "#67d5f5", "#9b8cff",
    "#7de3a2", "#ff9f68", "#ffffff", "#ffb3c6",
)
_FLAG_COLORS = ("#ff8fab", "#ffd166", "#70d6ff", "#b8a1ff", "#85e0a3", "#ffa46b")
_BALLOON_COLORS = ("#ff8fab", "#ffd166", "#70d6ff", "#b8a1ff")
_SPRINKLE_COLORS = ("#ff5d8f", "#ffd166", "#49c6f5", "#ffffff", "#7be495")


class BirthdayEffect:
    """一只桌宠的生日庆祝状态，可在任意尺寸下绘制。"""

    DURATION = BIRTHDAY_DURATION

    def __init__(self):
        self.started = None
        self._confetti = []
        self._balloons = []
        self._sprinkles = []
        self._prepare_particles()

    def _prepare_particles(self):
        rng = random.Random()
        self._confetti = [
            {
                "x": rng.random(),
                "y": rng.random(),
                "speed": rng.uniform(0.11, 0.21),
                "drift": rng.uniform(-0.035, 0.035),
                "sway": rng.uniform(0.015, 0.050),
                "sway_speed": rng.uniform(2.2, 3.8),
                "phase": rng.uniform(0.0, math.pi * 2),
                "spin": rng.uniform(-360.0, 360.0),
                "angle": rng.uniform(0.0, 360.0),
                "size": rng.uniform(0.024, 0.043),
                "color": rng.choice(_CONFETTI_COLORS),
                "shape": rng.randrange(3),
            }
            for _ in range(62)
        ]
        self._balloons = [
            {"x": 0.11, "y": 0.24, "scale": 0.92, "phase": 0.0, "color": _BALLOON_COLORS[0]},
            {"x": 0.89, "y": 0.20, "scale": 1.0, "phase": 1.4, "color": _BALLOON_COLORS[1]},
            {"x": 0.76, "y": 0.14, "scale": 0.72, "phase": 2.6, "color": _BALLOON_COLORS[2]},
            {"x": 0.22, "y": 0.13, "scale": 0.68, "phase": 3.4, "color": _BALLOON_COLORS[3]},
        ]
        # 蛋糕两层上的糖针：tier 0 是下层，tier 1 是上层
        self._sprinkles = []
        for tier, count in ((0, 16), (1, 9)):
            for _ in range(count):
                self._sprinkles.append({
                    "tier": tier,
                    "u": rng.uniform(0.08, 0.92),
                    "v": rng.uniform(0.42, 0.86),
                    "angle": rng.uniform(-65.0, 65.0),
                    "length": rng.uniform(0.035, 0.075),
                    "color": rng.choice(_SPRINKLE_COLORS),
                })

    # ---------- 生命周期 ----------
    def start(self, now=None):
        self.started = time.monotonic() if now is None else float(now)
        self._prepare_particles()

    def stop(self):
        self.started = None

    def elapsed(self, now=None):
        if self.started is None:
            return None
        now = time.monotonic() if now is None else float(now)
        return max(0.0, now - self.started)

    def is_active(self, now=None):
        elapsed = self.elapsed(now)
        return elapsed is not None and 0.0 <= elapsed < self.DURATION

    def _state(self, now=None):
        elapsed = self.elapsed(now)
        if elapsed is None or elapsed < 0.0 or elapsed >= self.DURATION:
            return None, 0.0
        fade = 1.0 if self.DURATION - elapsed >= 0.9 else max(
            0.0, (self.DURATION - elapsed) / 0.9
        )
        return elapsed, fade

    # ---------- 背景层（桌宠身后） ----------
    def paint_backdrop(self, painter, width, height, now=None):
        elapsed, fade = self._state(now)
        if elapsed is None or width <= 0 or height <= 0:
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setOpacity(fade)
        self._paint_bunting(painter, float(width), float(height), elapsed)
        self._paint_balloons(painter, float(width), float(height), elapsed)
        painter.restore()

    def _paint_bunting(self, painter, width, height, elapsed):
        top = height * 0.045
        sag = height * 0.055
        count = 12
        path = QPainterPath()
        points = []
        for i in range(count + 1):
            t = i / count
            x = width * t
            y = top + math.sin(math.pi * t) * sag + math.sin(elapsed * 2.0 + t * 5.0) * 0.8
            points.append(QPointF(x, y))
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 150), max(1.0, width * 0.006)))
        painter.drawPath(path)

        flag_count = 9
        flag_w = width / flag_count * 0.44
        flag_h = height * 0.070
        for i in range(flag_count):
            t = (i + 0.5) / flag_count
            x = width * t
            y = top + math.sin(math.pi * t) * sag + math.sin(elapsed * 2.0 + t * 5.0) * 0.8
            path = QPainterPath()
            path.moveTo(x - flag_w / 2.0, y)
            path.lineTo(x + flag_w / 2.0, y)
            path.lineTo(x, y + flag_h)
            path.closeSubpath()
            color = QColor(_FLAG_COLORS[i % len(_FLAG_COLORS)])
            painter.setPen(QPen(QColor(255, 255, 255, 100), 0.8))
            painter.setBrush(color)
            painter.drawPath(path)

    def _paint_balloons(self, painter, width, height, elapsed):
        unit = min(width, height)
        for balloon in self._balloons:
            scale = balloon["scale"]
            bw = unit * 0.145 * scale
            bh = bw * 1.24
            bob = math.sin(elapsed * 2.2 + balloon["phase"]) * height * 0.018
            cx = balloon["x"] * width
            cy = balloon["y"] * height + bob
            color = QColor(balloon["color"])

            # 气球线
            string = QPainterPath()
            string.moveTo(cx, cy + bh * 0.52)
            string.cubicTo(
                cx - bw * 0.40, cy + bh * 0.82,
                cx + bw * 0.32, cy + bh * 1.05,
                cx + bw * 0.05, cy + bh * 1.55,
            )
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 155), max(0.8, unit * 0.007)))
            painter.drawPath(string)

            # 气球本体与高光
            gradient = QRadialGradient(
                QPointF(cx - bw * 0.22, cy - bh * 0.24), bh * 0.95,
            )
            light = QColor(color).lighter(150)
            light.setAlpha(255)
            gradient.setColorAt(0.0, light)
            gradient.setColorAt(0.50, color)
            gradient.setColorAt(1.0, color.darker(135))
            painter.setBrush(QBrush(gradient))
            painter.setPen(QPen(QColor(255, 255, 255, 75), max(0.8, unit * 0.006)))
            painter.drawEllipse(QPointF(cx, cy), bw / 2.0, bh / 2.0)

            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 110))
            painter.drawEllipse(
                QPointF(cx - bw * 0.15, cy - bh * 0.17), bw * 0.095, bh * 0.065,
            )
            knot = QPainterPath()
            knot.moveTo(cx, cy + bh * 0.50)
            knot.lineTo(cx - bw * 0.09, cy + bh * 0.60)
            knot.lineTo(cx + bw * 0.09, cy + bh * 0.60)
            knot.closeSubpath()
            painter.setBrush(color.darker(115))
            painter.drawPath(knot)

    # ---------- 前景层（桌宠身前） ----------
    def paint(self, painter, width, height, now=None):
        elapsed, fade = self._state(now)
        if elapsed is None or width <= 0 or height <= 0:
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setOpacity(fade)
        self._paint_confetti(painter, float(width), float(height), elapsed)
        self._paint_cake(painter, float(width), float(height), elapsed)
        painter.restore()

    def _paint_confetti(self, painter, width, height, elapsed):
        unit = min(width, height)
        for piece in self._confetti:
            y_norm = (piece["y"] + piece["speed"] * elapsed) % 1.10 - 0.05
            x_norm = (
                piece["x"] + piece["drift"] * elapsed
                + math.sin(elapsed * piece["sway_speed"] + piece["phase"]) * piece["sway"]
            )
            x = x_norm * width
            y = y_norm * height
            size = max(2.4, piece["size"] * unit)
            painter.save()
            painter.translate(x, y)
            painter.rotate(piece["angle"] + piece["spin"] * elapsed)
            painter.setPen(Qt.NoPen)
            color = QColor(piece["color"])
            color.setAlpha(235)
            painter.setBrush(color)
            shape = piece["shape"]
            if shape == 0:
                painter.drawRoundedRect(
                    QRectF(-size / 2.0, -size * 0.30, size, size * 0.60),
                    size * 0.18, size * 0.18,
                )
            elif shape == 1:
                painter.drawEllipse(QRectF(-size * 0.34, -size * 0.50, size * 0.68, size))
            else:
                painter.drawRect(QRectF(-size * 0.50, -size * 0.22, size, size * 0.44))
            painter.restore()

    def _paint_cake(self, painter, width, height, elapsed):
        cake_w = min(width * 0.58, height * 0.58)
        if cake_w < 24.0:
            return
        cx = width / 2.0
        base_y = height - max(3.0, height * 0.02)

        plate_h = cake_w * 0.075
        bottom_h = cake_w * 0.25
        top_h = cake_w * 0.19
        candle_h = cake_w * 0.25

        plate_rect = QRectF(cx - cake_w * 0.64, base_y - plate_h, cake_w * 1.28, plate_h * 1.35)
        bottom_rect = QRectF(
            cx - cake_w * 0.50, plate_rect.top() - bottom_h + 1.0, cake_w, bottom_h,
        )
        top_rect = QRectF(
            cx - cake_w * 0.335, bottom_rect.top() - top_h + 1.5, cake_w * 0.67, top_h,
        )

        # 盘子
        painter.setPen(QPen(QColor("#d7c6ac"), max(1.0, cake_w * 0.012)))
        painter.setBrush(QColor("#f7f0e2"))
        painter.drawEllipse(plate_rect)

        # 下层（粉色）与糖针
        self._paint_tier(
            painter, bottom_rect, tier=0,
            top_color=QColor("#ffb8cf"), bottom_color=QColor("#ef7ea6"),
            border_color=QColor("#d15c84"), icing_color=QColor("#fff0f6"),
        )

        # 蜡烛（先画，底部会被上层蛋糕遮住）
        candle_colors = ("#ff8fab", "#ffd166", "#7dd3fc")
        for index, offset in enumerate((-0.20, 0.0, 0.20)):
            x = cx + cake_w * offset
            candle_w = max(2.4, cake_w * 0.050)
            base = top_rect.top() + top_h * 0.34
            height_c = candle_h * (0.90 if index != 1 else 1.0)
            top_y = base - height_c
            candle_rect = QRectF(x - candle_w / 2.0, top_y, candle_w, height_c)
            gradient = QLinearGradient(candle_rect.topLeft(), candle_rect.topRight())
            base_color = QColor(candle_colors[index])
            gradient.setColorAt(0.0, base_color.lighter(120))
            gradient.setColorAt(0.5, base_color)
            gradient.setColorAt(1.0, base_color.darker(118))
            painter.setPen(QPen(base_color.darker(135), max(0.6, candle_w * 0.12)))
            painter.setBrush(QBrush(gradient))
            painter.drawRoundedRect(candle_rect, candle_w * 0.30, candle_w * 0.30)
            # 蜡烛上的斜纹
            painter.setPen(QPen(QColor(255, 255, 255, 155), max(0.7, candle_w * 0.16)))
            for k in range(3):
                yy = top_y + height_c * (0.22 + 0.25 * k)
                painter.drawLine(
                    QPointF(x - candle_w * 0.36, yy + candle_w * 0.22),
                    QPointF(x + candle_w * 0.36, yy - candle_w * 0.22),
                )
            # 烛芯与火焰
            painter.setPen(QPen(QColor("#5b3a1e"), max(0.8, candle_w * 0.20)))
            painter.drawLine(QPointF(x, top_y), QPointF(x, top_y - candle_w * 0.45))
            flicker = 0.88 + 0.12 * math.sin(elapsed * 11.0 + index * 1.9)
            flame_h = max(4.0, cake_w * 0.115) * flicker
            flame_w = flame_h * 0.48
            flame_cx = x + math.sin(elapsed * 8.0 + index * 1.3) * flame_w * 0.10
            flame_cy = top_y - candle_w * 0.45 - flame_h * 0.48
            halo = QRadialGradient(QPointF(flame_cx, flame_cy), flame_h * 1.7)
            halo.setColorAt(0.0, QColor(255, 205, 80, int(100 + 30 * flicker)))
            halo.setColorAt(1.0, QColor(255, 205, 80, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(halo))
            painter.drawEllipse(
                QPointF(flame_cx, flame_cy), flame_h * 1.15, flame_h * 1.15,
            )
            flame = QPainterPath()
            flame.moveTo(flame_cx, flame_cy - flame_h * 0.56)
            flame.cubicTo(
                flame_cx + flame_w * 0.92, flame_cy - flame_h * 0.05,
                flame_cx + flame_w * 0.62, flame_cy + flame_h * 0.56,
                flame_cx, flame_cy + flame_h * 0.56,
            )
            flame.cubicTo(
                flame_cx - flame_w * 0.62, flame_cy + flame_h * 0.56,
                flame_cx - flame_w * 0.92, flame_cy - flame_h * 0.05,
                flame_cx, flame_cy - flame_h * 0.56,
            )
            flame_gradient = QLinearGradient(
                QPointF(flame_cx, flame_cy - flame_h * 0.55),
                QPointF(flame_cx, flame_cy + flame_h * 0.56),
            )
            flame_gradient.setColorAt(0.0, QColor("#ffd166"))
            flame_gradient.setColorAt(0.55, QColor("#ff9f1c"))
            flame_gradient.setColorAt(1.0, QColor("#ff6b35"))
            painter.setBrush(QBrush(flame_gradient))
            painter.drawPath(flame)
            painter.setBrush(QColor(255, 247, 200, 230))
            painter.drawEllipse(
                QPointF(flame_cx, flame_cy + flame_h * 0.15),
                flame_w * 0.24, flame_h * 0.24,
            )

        # 上层（奶油色）与糖针
        self._paint_tier(
            painter, top_rect, tier=1,
            top_color=QColor("#fff2cc"), bottom_color=QColor("#ffd18a"),
            border_color=QColor("#dfa757"), icing_color=QColor("#fffaf0"),
        )

    def _paint_tier(
        self, painter, rect, tier, top_color, bottom_color, border_color, icing_color,
    ):
        radius = max(2.0, rect.height() * 0.20)
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)

        painter.save()
        painter.setClipPath(clip)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, top_color)
        gradient.setColorAt(1.0, bottom_color)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(gradient))
        painter.drawRect(rect)

        # 顶部糖霜与波浪边
        icing_h = rect.height() * 0.30
        painter.setBrush(icing_color)
        painter.drawRect(QRectF(rect.left(), rect.top(), rect.width(), icing_h + rect.height() * 0.04))
        scallop_r = rect.height() * 0.085
        scallop_step = max(4.0, rect.width() / 7.0)
        x = rect.left() + scallop_step * 0.35
        while x < rect.right() + scallop_r:
            painter.drawEllipse(
                QPointF(x, rect.top() + icing_h + rect.height() * 0.02),
                scallop_r, scallop_r * 0.90,
            )
            x += scallop_step

        # 糖针
        painter.setPen(Qt.NoPen)
        for sprinkle in self._sprinkles:
            if sprinkle["tier"] != tier:
                continue
            sx = rect.left() + rect.width() * sprinkle["u"]
            sy = rect.top() + rect.height() * sprinkle["v"]
            length = rect.height() * sprinkle["length"]
            painter.save()
            painter.translate(sx, sy)
            painter.rotate(sprinkle["angle"])
            color = QColor(sprinkle["color"])
            color.setAlpha(230)
            painter.setPen(QPen(color, max(1.1, rect.height() * 0.035), Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(-length / 2.0, 0.0), QPointF(length / 2.0, 0.0))
            painter.restore()
        painter.restore()

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(border_color, max(1.0, rect.width() * 0.010)))
        painter.drawRoundedRect(rect, radius, radius)

        # 蛋糕层的底部阴影，让上下层有层次
        painter.setPen(QPen(QColor(120, 50, 70, 65), max(1.2, rect.width() * 0.014)))
        painter.drawLine(
            QPointF(rect.left() + rect.width() * 0.08, rect.bottom() - 0.5),
            QPointF(rect.right() - rect.width() * 0.08, rect.bottom() - 0.5),
        )
