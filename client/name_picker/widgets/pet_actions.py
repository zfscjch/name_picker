# -*- coding: utf-8 -*-
"""桌宠动作帧：按外观读取 client/pets/pet_actions.json 里的动作定义并切片播放。

每个外观的 ``pet_action`` 指向一张 8 列的动作表（每格 192×208）。动作表的
行、帧数、帧间隔、菜单文字等全部来自 JSON，不再写死在代码里：

- 六套 Q 版外观使用 llm-pet 的 9 行动作表（client/pets/pet_actions_*_chibi.webp），
  行走也取自同一张表；动作表与 JSON 都集中在 ``client/pets``。
- JSON 内的 ``pet_action`` / ``static`` 是相对 ``client/pets`` 的文件名，打包后
  通过 ``_MEIPASS/pets`` 读取。
"""
import os
import math
import time
import logging

from PyQt5.QtCore import QObject, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QPainter, QPixmap
from PyQt5.QtWidgets import QWidget

from ..pet_appearance import find_action, get_current_appearance, pet_asset_path

logger = logging.getLogger(__name__)

CELL_W, CELL_H = 192, 208
DEFAULT_SHEET_FILE = "pet_actions_deepseek_chibi.webp"

_sheet_cache = {}
_frames_cache = {}


def load_action_sheet(appearance=None):
    """加载某个外观的动作表；文件缺失时返回 None。"""
    if appearance is None:
        appearance = get_current_appearance()
    if not appearance:
        return None
    filename = appearance.get("pet_action") or DEFAULT_SHEET_FILE
    path = pet_asset_path(filename)
    if path in _sheet_cache:
        return _sheet_cache[path] or None
    pixmap = QPixmap(path) if os.path.exists(path) else QPixmap()
    if pixmap.isNull():
        # WebP 需要 Qt 的 qwebp 图片插件；打包时漏带会在启动日志里留下这条警告。
        logger.warning(
            "无法加载桌宠动作表：%s（文件缺失，或 Qt 缺少对应的图片格式插件）", path
        )
    _sheet_cache[path] = pixmap if not pixmap.isNull() else False
    return _sheet_cache[path] or None


def load_action_frames(appearance=None) -> dict:
    """按外观把动作表切成 {动作 id: [QPixmap, ...]}，结果缓存。"""
    if appearance is None:
        appearance = get_current_appearance()
    if not appearance:
        return {}
    sheet = load_action_sheet(appearance)
    if sheet is None:
        return {}

    signature = (
        appearance.get("pet_action") or DEFAULT_SHEET_FILE,
        tuple(
            (action.get("id"), action.get("row"), action.get("frames"))
            for action in appearance.get("actions") or []
        ),
    )
    cached = _frames_cache.get(signature)
    if cached is not None:
        return cached

    frames = {}
    for action in appearance.get("actions") or []:
        row = action.get("row")
        count = int(action.get("frames") or 0)
        if row is None or count <= 0:
            continue
        row = int(row)
        items = []
        for col in range(count):
            items.append(sheet.copy(col * CELL_W, row * CELL_H, CELL_W, CELL_H))
        frames[action["id"]] = items
    _frames_cache[signature] = frames
    return frames


def action_intervals(appearance) -> dict:
    """动作 id → 每帧毫秒数。"""
    intervals = {}
    for action in (appearance or {}).get("actions") or []:
        action_id = action.get("id")
        if action_id:
            intervals[action_id] = max(10, int(action.get("interval_ms") or 150))
    return intervals


class ActionPlayer(QObject):
    """在桌宠窗口里播放动作帧。

    - loop=True 且给了 duration_ms：循环播放，时间到后结束；
    - hold_last=True：播到最后一帧后停住（睡觉用），直到 stop()；
    - 其余情况播完发出 finished。
    """

    frame_changed = pyqtSignal()
    finished = pyqtSignal()

    def __init__(self, parent=None, frames=None, intervals=None):
        super().__init__(parent)
        self._frames = dict(frames or {})
        self._intervals = dict(intervals or {})
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.name = None
        self._index = 0
        self._loop = False
        self._hold_last = False
        self._holding = False
        self._until = 0.0

    def set_frames(self, frames, intervals=None):
        """切换外观时替换动作帧与帧间隔；当前播放的动作会被停掉。"""
        self.stop()
        self._frames = dict(frames or {})
        self._intervals = dict(intervals or {})

    def has(self, name: str) -> bool:
        return bool(self._frames.get(name))

    def play(self, name, loop=False, duration_ms=0, hold_last=False) -> bool:
        frames = self._frames.get(name)
        if not frames:
            return False
        if (
            name == self.name
            and self._timer.isActive()
            and loop
            and not self._holding
        ):
            return True

        self.name = name
        self._index = 0
        self._loop = bool(loop)
        self._hold_last = bool(hold_last)
        self._holding = False
        self._until = (time.monotonic() + duration_ms / 1000.0) if duration_ms else 0.0
        self._timer.setInterval(int(self._intervals.get(name, 150)))
        self._timer.start()
        self.frame_changed.emit()
        return True

    def stop(self):
        was_active = self.name is not None
        self._timer.stop()
        self.name = None
        self._index = 0
        self._holding = False
        if was_active:
            self.frame_changed.emit()

    def current(self):
        frames = self._frames.get(self.name or "")
        if not frames:
            return None
        return frames[min(self._index, len(frames) - 1)]

    @property
    def holding(self) -> bool:
        return self._holding

    def _tick(self):
        frames = self._frames.get(self.name or "")
        if not frames:
            self.stop()
            return

        if self._until and time.monotonic() >= self._until:
            self._finish()
            return

        if self._index + 1 >= len(frames):
            if self._loop:
                self._index = 0
                self.frame_changed.emit()
                return
            self._index = len(frames) - 1
            self._finish()
            return

        self._index += 1
        self.frame_changed.emit()

    def _finish(self):
        self._timer.stop()
        if self._hold_last:
            self._holding = True
            self.frame_changed.emit()
            return
        self.name = None
        self._holding = False
        self.frame_changed.emit()
        self.finished.emit()


class ActionFish(QWidget):
    """防拖堂页上的大肥鱼：透明背景，播完睡觉动作后定格，并轻微呼吸浮动。"""

    def __init__(self, action="sleep", size=300, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        appearance = get_current_appearance()
        frames_map = load_action_frames(appearance) if appearance else {}
        spec = find_action(appearance, action)
        if spec and frames_map.get(action):
            self._frames = frames_map.get(action) or []
            interval = spec.get("interval_ms", 150)
        else:
            # 该外观没有睡觉动作时，退回待机帧
            idle_spec = find_action(appearance, "idle")
            self._frames = frames_map.get("idle") or []
            interval = idle_spec.get("interval_ms", 180) if idle_spec else 180
        static_name = (appearance or {}).get("static") or ""
        self._fallback = QPixmap(pet_asset_path(static_name)) if static_name else QPixmap()
        self._index = 0
        self._phase = 0.0

        frame_h = max(1, int(size * CELL_H / CELL_W))
        self.setFixedSize(int(size), frame_h)

        self._timer = QTimer(self)
        self._timer.setInterval(max(10, int(interval)))
        self._timer.timeout.connect(self._tick)
        if self._frames:
            self._timer.start()

        self._bob = QTimer(self)
        self._bob.setInterval(60)
        self._bob.timeout.connect(self._on_bob)
        self._bob.start()

    def _tick(self):
        if not self._frames:
            return
        if self._index + 1 < len(self._frames):
            self._index += 1
            self.update()
        else:
            self._timer.stop()

    def _on_bob(self):
        self._phase += 0.08
        if self._phase > math.pi * 2:
            self._phase -= math.pi * 2
        self.update()

    def stop(self):
        """窗口关闭时停掉两个定时器，避免隐藏后还在空转。"""
        self._timer.stop()
        self._bob.stop()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.Antialiasing, True)

        if self._frames:
            frame = self._frames[min(self._index, len(self._frames) - 1)]
            offset = int(math.sin(self._phase) * 4)
        else:
            frame = self._fallback
            offset = 0

        if frame is None or frame.isNull():
            return

        scaled = frame.scaled(
            self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        x = (self.width() - scaled.width()) // 2
        y = (self.height() - scaled.height()) // 2 + offset
        painter.drawPixmap(x, y, scaled)
