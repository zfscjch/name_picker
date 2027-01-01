# -*- coding: utf-8 -*-
"""大肥鱼桌宠：点击抽名、自由散步、拖拽抛掷物理、气泡提醒、庆祝生日与右键菜单。"""
import os
import math
import time
import random
import datetime
import logging
from datetime import datetime as dt  # 用于 dt.now()

from PyQt5.QtCore import Qt, QTimer, QPoint, QPointF, QRect, QElapsedTimer
from PyQt5.QtGui import QColor, QCursor, QPainter, QPainterPath, QPixmap, QTransform
from PyQt5.QtWidgets import (
    QWidget, QMenu, QAction, QActionGroup, QMessageBox, QApplication,
)

from ..config import PET_SIZE_RATIO, PET_SIZE_MIN, PET_SIZE_MAX
from ..pet_config import load_pet_config, save_pet_config, DEFAULT_PHYSICS
from ..pet_appearance import (
    get_current_appearance, load_appearance_config, pet_asset_path,
    set_current_appearance,
)
from ..menu_style import apply_menu_style
from ..autostart import set_autostart, is_autostart_enabled, last_error
from .speech_bubble import SpeechBubble
from .pet_result import PetResultDialog
from .pet_physics import PhysicsBody, PhysicsWorld
from .pet_birthday import BirthdayEffect
from .pet_actions import (
    ActionPlayer, CELL_H, CELL_W, action_intervals, load_action_frames,
    load_action_sheet,
)

logger = logging.getLogger(__name__)

# 行走动画的默认节奏（pets/pet_actions.json 的 walk 段未指定时使用）
WALK_FRAME_MS = 150
WALK_BOB_PX = 4.0
WALK_BOB_COUNT = 2.0

# 行走方式
WALK_MODE_ROAM = "roam"      # 自由散步：在桌面范围内随机换目标点
WALK_MODE_FOLLOW = "follow"  # 跟着鼠标走
WALK_MODE_STILL = "still"    # 原地待机

# 垂直方向走得比水平慢一点，看起来更像"挪"而不是"飘"
VERTICAL_SPEED_RATIO = 0.78

CHATTER_LINES = [
    "今天也要加油鸭～",
    "有人想被点到吗？",
    "休息一下，看看窗外吧",
    "我在这儿陪你～",
    "要不要抽个人玩玩？",
    "咕噜咕噜…",
    "窗外的云好像小鱼干",
    "坐久了记得起来走两步哦",
]
HOVER_LINES = ["在呢～", "要抽人吗？", "找我玩吗？", "嗯？怎么啦"]
DROP_LINES = ["放我下来啦～", "晕乎乎的…", "下次轻一点嘛"]
WAKE_LINES = ["唔…我醒啦", "呼啊——睡得好香", "诶？要抽人了吗？"]

# 闲置多久后开始打瞌睡（秒）：安静模式更快犯困，活泼模式慢一点
SLEEP_AFTER_SECONDS = 150
CALM_SLEEP_AFTER_SECONDS = 90

# 安静模式：走得更慢、待机动作更慢、随机说话与打招呼更少
CALM_SPEED_FACTOR = 0.65
CALM_IDLE_FRAME_SECONDS = 2.4
ACTIVE_IDLE_FRAME_SECONDS = 0.6


def load_walk_animation(appearance=None):
    """从外观 ``pet_action`` 指向的动作表按行切出行走帧。

    ``appearance["walk"]`` 来自 pets/pet_actions.json：``row`` 是朝左的行走行，
    ``right_row`` 是朝右的行走行。只给一行时，用它水平镜像补出另一方向
    （只给 right_row 时先镜像成朝左的主序列，朝右仍用原画）；``frames``
    是取该行前多少列。返回 dict：
      frames / right_frames: list[QPixmap]
      count:      int             朝左行走的帧数
      frame_size: (w, h)          单帧尺寸
      frame_ms / bob_px / bob_count: 步态节奏与起伏参数
      stride_px / speed_factor:   每个循环的实际位移、外观速度倍率
      frame_order:                最终播放顺序（原始帧下标，可少于整行）
    """
    appearance = appearance or {}
    walk_cfg = appearance.get("walk") or {}
    try:
        row = int(walk_cfg.get("row"))
    except (TypeError, ValueError):
        row = None
    try:
        count = max(0, int(walk_cfg.get("frames") or 0))
    except (TypeError, ValueError):
        count = 0
    try:
        right_row = int(walk_cfg.get("right_row"))
    except (TypeError, ValueError):
        right_row = None
    result = {
        "frames": [],
        "right_frames": [],
        "frame_order": [],
        "count": 0,
        "frame_size": (0, 0),
        "frame_ms": max(5.0, float(walk_cfg.get("frame_ms") or WALK_FRAME_MS)),
        "stride_px": max(0.0, float(walk_cfg.get("stride_px") or 0.0)),
        "speed_factor": max(0.01, float(walk_cfg.get("speed_factor") or 1.0)),
        "bob_px": max(0.0, float(walk_cfg.get("bob_px", WALK_BOB_PX))),
        "bob_count": max(0.0, float(walk_cfg.get("bob_count", WALK_BOB_COUNT))),
    }
    has_source_row = row is not None or right_row is not None
    sheet = load_action_sheet(appearance) if has_source_row and count > 0 else None
    if sheet is None:
        return result

    def slice_row(row_index):
        row_index = int(row_index)
        top = row_index * CELL_H
        if row_index < 0 or top + CELL_H > sheet.height():
            return []
        frames = []
        for col in range(count):
            left = col * CELL_W
            if left + CELL_W > sheet.width():
                break
            frame = sheet.copy(left, top, CELL_W, CELL_H)
            if not frame.isNull():
                frames.append(frame)
        return frames

    frames = slice_row(row) if row is not None else []
    right_frames = slice_row(right_row) if right_row is not None else []
    # 原始动作表负责提供姿态素材，具体播放顺序由 frame_order 按步态阶段指定。
    # 顺序对左右两份原始行同时生效；只取部分帧可以去掉原表里多余的重复步。
    order = []
    order_raw = walk_cfg.get("frame_order")
    if isinstance(order_raw, (list, tuple)) and order_raw:
        try:
            parsed = [int(item) for item in order_raw]
        except (TypeError, ValueError):
            parsed = []
        if (
            len(parsed) == len(order_raw)
            and len(set(parsed)) == len(parsed)
            and all(0 <= index < count for index in parsed)
        ):
            order = parsed
    if order:
        if len(frames) == count:
            frames = [frames[index] for index in order]
        if len(right_frames) == count:
            right_frames = [right_frames[index] for index in order]
    else:
        order = list(range(count))
    if not frames and right_frames:
        # 有些皮肤的某一方向整行都有拉伸/残影，只保留干净的一行并镜像复用。
        frames = [
            frame.transformed(QTransform().scale(-1.0, 1.0))
            for frame in right_frames
        ]
        frames = [frame for frame in frames if not frame.isNull()]
    if not frames:
        return result
    result.update({
        "frames": frames,
        "right_frames": right_frames,
        "frame_order": order,
        "count": len(frames),
        "frame_size": (frames[0].width(), frames[0].height()),
    })
    return result


class FishPet(QWidget):
    """桌宠。原始桌宠与克隆体共用该类；克隆体的外观独立于全局配置。"""

    def __init__(self, owner, *, is_clone=False, appearance_id=None, position=None):
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.owner = owner
        self.is_clone = bool(is_clone)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        pet_size = self._calc_pet_size()
        self.setFixedSize(pet_size, pet_size)
        self.setToolTip("左键抽人｜中键摸摸头｜右键菜单")

        # 1. 外观与动作配置（pet_actions.json）：当前外观、动作表、行走素材
        self._appearance_config = load_appearance_config()
        self._appearance = None
        self._action_specs = {}
        self._action_frames = {}
        self.pixmap = QPixmap()

        # 行走参数先给默认值，随后由 _apply_appearance 按外观覆盖
        self._walk_frames = []
        self._walk_right_frames = []
        self._walk_frame_count = 0
        self._walk_frame_size = (CELL_W, CELL_H)
        self._walk_frame_ms = float(WALK_FRAME_MS)
        self._walk_stride_px = 0.0
        self._walk_speed_factor = 1.0
        self._bob_px = float(WALK_BOB_PX)
        self._bob_count = float(WALK_BOB_COUNT)

        self._actions = ActionPlayer(self)
        self._actions.frame_changed.connect(self.update)
        self._actions.finished.connect(self._on_action_finished)

        appearance = None
        if self.is_clone:
            appearance = self._find_appearance(self._appearance_config, appearance_id)
        if appearance is None:
            appearance = get_current_appearance(self._appearance_config)
        if appearance is not None:
            self._apply_appearance(appearance)
        else:
            # 外观配置缺失时保持空图，至少保证程序能启动
            self.pixmap = QPixmap()
            self._set_walk_animation(load_walk_animation())
        self._sleeping = False
        self._last_interaction = time.monotonic()

        # 3. 行走状态：位置用浮点累积，避免 16ms 定时器下四舍五入抖动
        self._walk_frame_pos = 0.0
        self._walk_x = float(self.x())
        self._walk_y = float(self.y())
        self._walk_last_ms = 0
        self._walk_clock = QElapsedTimer()
        self._walk_mode = WALK_MODE_ROAM
        self._is_walking = False   # 行走会话（受时间表控制）
        self._is_moving = False    # 当前是否在迈步（False = 原地休息）
        self._facing = -1          # 面朝方向：-1 左，1 右
        self._walk_speed = 2       # 每 50ms 的像素（来自 pet_config.json 的 walk.walk_speed）
        self._walk_boost_until = 0.0
        self._walk_override_until = 0.0
        self._target: QPointF = None
        self._pause_until = 0.0
        self._follow_resting = False

        # 拖拽松手后的物理状态；正常散步不经过物理引擎，仍按原散步逻辑运行
        self._physics_active = False
        self._physics_enabled = True
        self._physics_gravity = float(DEFAULT_PHYSICS["gravity"])
        self._physics_restitution = float(DEFAULT_PHYSICS["restitution"])
        self._physics_air_drag = float(DEFAULT_PHYSICS["air_drag"])
        self._physics_friction = float(DEFAULT_PHYSICS["friction"])
        self._physics_world = None
        self._physics_body = None
        self._drag_samples = []
        self._physics_clock = QElapsedTimer()
        self._physics_last_ms = 0
        self._load_physics_config()

        # 4. 互动 / 特效状态
        self._interaction_enabled = True
        self._calm = True          # 默认安静一点，避免平时太活跃
        self._chatter_enabled = True
        self._dragging = False
        self._press_pos: QPoint = None
        self._drag_offset: QPoint = None
        self._phase = 0.0
        self._hearts = []
        self._jump_started = None
        self._jump_peak = 0.0
        self._jump_duration = 0.55
        self._hover_started = None
        self._hover_cooldown_until = 0.0
        self._drop_cooldown_until = 0.0

        self._bubble = None
        self._result_dialog = None
        self._last_triggered = set()
        self._last_day = -1
        self._birthday = BirthdayEffect()
        self._birthday_running = False

        # 5. 定时器
        self._anim = QTimer(self)
        self._anim.setInterval(60)
        self._anim.timeout.connect(self._on_anim)
        self._anim.start()

        self._walk_timer = QTimer(self)
        self._walk_timer.setTimerType(Qt.PreciseTimer)
        self._walk_timer.setInterval(16)  # ≈60fps，帧间补间才顺
        self._walk_timer.timeout.connect(self._on_walk_tick)

        self._physics_timer = QTimer(self)
        self._physics_timer.setTimerType(Qt.PreciseTimer)
        self._physics_timer.setInterval(16)
        self._physics_timer.timeout.connect(self._on_physics_tick)

        self._fx_timer = QTimer(self)
        self._fx_timer.setTimerType(Qt.PreciseTimer)
        self._fx_timer.setInterval(16)
        self._fx_timer.timeout.connect(self._on_fx_tick)

        self._chatter_timer = QTimer(self)
        self._chatter_timer.setInterval(60000)
        self._chatter_timer.timeout.connect(self._maybe_chatter)
        self._chatter_timer.start()

        # 闲置太久会打瞌睡；任何互动都会把它叫醒
        self._sleep_timer = QTimer(self)
        self._sleep_timer.setInterval(30000)
        self._sleep_timer.timeout.connect(self._maybe_sleep)
        self._sleep_timer.start()

        self._schedule_timer = QTimer(self)
        self._schedule_timer.setInterval(60000)
        self._schedule_timer.timeout.connect(self._check_walk_schedule)
        self._schedule_timer.start()

        self._reminder_timer = QTimer(self)
        self._reminder_timer.setInterval(15000)
        self._reminder_timer.timeout.connect(self._check_reminders)
        self._reminder_timer.start()

        self._place_default(position)
        QTimer.singleShot(2000, self._check_reminders)
        QTimer.singleShot(3000, self._check_walk_schedule)

    # ---------- 外观与动作配置 ----------
    def _set_walk_animation(self, walk):
        self._walk_frames = walk["frames"]
        self._walk_right_frames = walk["right_frames"]
        self._walk_frame_count = walk["count"]
        self._walk_frame_size = walk["frame_size"]
        self._walk_frame_ms = float(walk["frame_ms"])
        self._walk_stride_px = float(walk.get("stride_px") or 0.0)
        self._walk_speed_factor = float(walk.get("speed_factor") or 1.0)
        self._bob_px = float(walk["bob_px"])
        self._bob_count = float(walk["bob_count"])
        if self._walk_frame_size[0] <= 0 or self._walk_frame_size[1] <= 0:
            # 行走素材缺失时也要保证动作帧有地方画
            self._walk_frame_size = (CELL_W, CELL_H)

    def _apply_appearance(self, appearance):
        """应用一个外观：动作表与动作参数全部来自 pets/pet_actions.json。"""
        appearance = appearance or {}
        self._appearance = appearance
        self._action_specs = {
            action["id"]: action
            for action in appearance.get("actions") or []
            if action.get("id")
        }
        static_name = str(appearance.get("static") or "")
        self.pixmap = QPixmap(pet_asset_path(static_name)) if static_name else QPixmap()
        self._set_walk_animation(load_walk_animation(appearance))
        self._action_frames = load_action_frames(appearance)
        self._actions.set_frames(
            self._action_frames, action_intervals(appearance),
        )
        self._walk_frame_pos = 0.0
        self.update()

    def _current_action_spec(self) -> dict:
        """当前正在播放的动作在 JSON 中的定义。"""
        name = self._actions.name
        if not name:
            return {}
        return self._action_specs.get(name, {})

    @staticmethod
    def _find_appearance(config, appearance_id):
        target = str(appearance_id or "").strip()
        if not target:
            return None
        for item in (config or {}).get("appearances") or []:
            if item.get("id") == target:
                return item
        return None

    def _reload_appearance_config(self):
        """右键菜单打开前重新读一次 pet_actions.json，改 JSON 后无需重启即可生效。

        克隆体保持自己当前的外观 id，不会跟随全局 ``pet_config.json`` 的
        ``appearance`` 字段变化。
        """
        config = load_appearance_config()
        if self.is_clone:
            appearance = self._find_appearance(
                config, (self._appearance or {}).get("id"),
            ) or get_current_appearance(config)
        else:
            appearance = get_current_appearance(config)
        if (
            config == self._appearance_config
            and (appearance or {}).get("id") == (self._appearance or {}).get("id")
        ):
            return
        self._appearance_config = config
        if appearance is not None:
            self._actions.stop()
            self._apply_appearance(appearance)
        self.update()

    def _switch_appearance(self, appearance_id):
        """右键菜单「外观」切换。

        原始桌宠会把选择写进 pet_config.json；克隆体只切换自己的内存外观，
        不写全局配置，也不改 pet_actions.json，因此各桌宠互不影响。
        """
        appearance_id = str(appearance_id or "")
        if not appearance_id or appearance_id == (self._appearance or {}).get("id"):
            return
        self._appearance_config = load_appearance_config()
        appearance = self._find_appearance(self._appearance_config, appearance_id)
        if appearance is None:
            return
        self._wake_up(say=False)
        self._actions.stop()
        self._stop_walking()
        self._touch()
        self._apply_appearance(appearance)
        if not self.is_clone:
            set_current_appearance(appearance_id)
        self._pause_until = time.monotonic() + 0.4
        self._check_walk_schedule()
        self._say(f"现在是{appearance.get('name') or appearance_id}啦～", 2.5)

    # ---------- 物理引擎配置 ----------
    def _load_physics_config(self):
        """读取 pet_config.json 的 physics 段；个别字段异常时退回内置默认值。"""
        try:
            raw = load_pet_config().get("physics")
        except Exception:
            raw = None
        raw = raw if isinstance(raw, dict) else {}
        self._physics_enabled = bool(raw.get("enabled", DEFAULT_PHYSICS["enabled"]))
        self._physics_gravity = float(raw.get("gravity", DEFAULT_PHYSICS["gravity"]))
        self._physics_restitution = float(
            raw.get("restitution", DEFAULT_PHYSICS["restitution"])
        )
        self._physics_air_drag = float(raw.get("air_drag", DEFAULT_PHYSICS["air_drag"]))
        self._physics_friction = float(raw.get("friction", DEFAULT_PHYSICS["friction"]))

    # ---------- 行走：时间表与模式 ----------
    def _load_walk_config(self):
        """读取 pet_config.json 的 walk 段，返回时间范围列表。

        配置缺失时会由 pet_config 自动生成默认文件，因此正常情况下一定有值。
        """
        try:
            walk = load_pet_config().get("walk") or {}
        except Exception:
            return None
        try:
            self._walk_speed = max(1, int(walk.get("walk_speed", 2)))
        except (TypeError, ValueError):
            self._walk_speed = 2
        ranges = walk.get("walk_time_ranges")
        return ranges if isinstance(ranges, list) else None

    def _walk_allowed(self, time_ranges) -> bool:
        if not self._interaction_enabled or not self.isVisible():
            return False
        if self._physics_active:
            return False
        if self._birthday_running:
            return False
        if self._walk_mode == WALK_MODE_STILL:
            return False
        # 动作要求暂停走动（如「陪我学习」）时，别按时间表拉去散步
        if self._current_action_spec().get("pause_walk"):
            return False
        # 跟着鼠标是用户明确打开的模式，不受走动时间表限制
        if self._walk_mode == WALK_MODE_FOLLOW:
            return True
        if time.monotonic() < self._walk_override_until:
            return True
        if time_ranges is None:
            return False

        now_time = dt.now().time()
        for tr in time_ranges:
            try:
                start = dt.strptime(tr["start"], "%H:%M").time()
                end = dt.strptime(tr["end"], "%H:%M").time()
                if start <= end:
                    if start <= now_time <= end:
                        return True
                elif now_time >= start or now_time <= end:  # 跨零点的时间段
                    return True
            except Exception:
                continue
        return False

    def _check_walk_schedule(self):
        if self._physics_active:
            return
        time_ranges = self._load_walk_config()
        if self._walk_allowed(time_ranges):
            if not self._is_walking:
                self._start_walking()
        elif self._is_walking:
            self._stop_walking()

    def _start_walking(self):
        if self._physics_active or self._birthday_running:
            return
        self._wake_up(say=False)
        self._actions.stop()
        self._is_walking = True
        self._is_moving = self._walk_mode == WALK_MODE_FOLLOW
        self._facing = -1
        self._walk_frame_pos = 0.0
        self._walk_x = float(self.x())
        self._walk_y = float(self.y())
        self._target = None
        self._follow_resting = False
        if self._calm:
            self._pause_until = time.monotonic() + random.uniform(0.8, 1.8)
        else:
            self._pause_until = time.monotonic() + random.uniform(0.2, 0.6)
        self._walk_clock.start()
        self._walk_last_ms = 0
        self._walk_timer.start()
        self.update()

    def _stop_walking(self):
        self._is_walking = False
        self._is_moving = False
        self._walk_timer.stop()
        self._walk_frame_pos = 0.0
        self.update()

    def _current_speed(self) -> float:
        speed = float(self._walk_speed) * self._walk_speed_factor
        if self._calm:
            speed *= CALM_SPEED_FACTOR
        if time.monotonic() < self._walk_boost_until:
            speed *= 1.6
        return speed

    def _sync_position(self, screen):
        max_x = max(screen.left(), screen.right() - self.width())
        max_y = max(screen.top(), screen.bottom() - self.height())
        x = min(max(self._walk_x, float(screen.left())), float(max_x))
        y = min(max(self._walk_y, float(screen.top())), float(max_y))
        self._walk_x = float(x)
        self._walk_y = float(y)
        self.move(int(round(x)), int(round(y)))

    def _pick_roam_target(self) -> QPointF:
        screen = QApplication.primaryScreen().availableGeometry()
        max_x = max(screen.left(), screen.right() - self.width())
        max_y = max(screen.top(), screen.bottom() - self.height())
        fallback = QPointF(self._walk_x, self._walk_y)
        for _ in range(10):
            x = random.uniform(float(screen.left()), float(max_x))
            y = random.uniform(float(screen.top()), float(max_y))
            fallback = QPointF(x, y)
            if math.hypot(x - self._walk_x, y - self._walk_y) >= self.width() * 0.9:
                break
        return fallback

    def _advance_frame(self, dt, moved_px=None):
        """推进行走帧。

        配置了 ``stride_px`` 时按这一帧真正移动的像素数推进：一个完整循环正好走
        ``stride_px``，所以直走、斜走和加减速时脚步都与实际位移同步，不会“滑步”。
        没有 ``stride_px`` 的旧配置继续按时间与 ``frame_ms`` 播放。
        """
        count = self._walk_frame_count
        if count <= 0:
            return
        if self._walk_stride_px > 0 and moved_px is not None:
            self._walk_frame_pos = (
                self._walk_frame_pos
                + max(0.0, float(moved_px)) / self._walk_stride_px * count
            ) % count
        elif self._walk_frame_ms > 0:
            # 旧式定时步态：安静模式下与移动一起放慢。
            rate = CALM_SPEED_FACTOR if self._calm else 1.0
            self._walk_frame_pos = (
                self._walk_frame_pos + dt / self._walk_frame_ms * rate
            ) % count

    def _step_towards_target(self, dt) -> bool:
        """朝 _target 走一步；走到则返回 True。"""
        target = self._target
        if target is None:
            return True
        screen = QApplication.primaryScreen().availableGeometry()
        step = self._current_speed() * dt / 50.0
        dx = target.x() - self._walk_x
        dy = target.y() - self._walk_y
        dist = math.hypot(dx, dy)
        if dist <= max(1.5, step):
            self._walk_x = target.x()
            self._walk_y = target.y()
            self._sync_position(screen)
            return True

        ux, uy = dx / dist, dy / dist
        if abs(ux) > 0.15:
            self._facing = 1 if ux > 0 else -1
        self._walk_x += ux * step
        self._walk_y += uy * step * VERTICAL_SPEED_RATIO
        self._sync_position(screen)
        return False

    def _tick_roam(self, dt, now):
        if self._is_moving:
            old_x, old_y = self._walk_x, self._walk_y
            arrived = self._step_towards_target(dt)
            moved = math.hypot(self._walk_x - old_x, self._walk_y - old_y)
            self._advance_frame(dt, moved)
            if arrived:
                self._is_moving = False
                self._walk_frame_pos = 0.0
                if self._calm:
                    self._pause_until = now + random.uniform(1.8, 4.5)
                else:
                    self._pause_until = now + random.uniform(0.8, 2.4)
        elif now >= self._pause_until:
            # 安静模式下有时干脆多站一会儿，不急着赶路
            if self._calm and random.random() < 0.3:
                self._pause_until = now + random.uniform(3.0, 6.0)
                return
            self._target = self._pick_roam_target()
            self._is_moving = True
            self._walk_frame_pos = 0.0

    def _follow_target(self) -> QPointF:
        """鼠标位置换算成"宠物左上角目标"，并夹在屏幕内。"""
        cursor = QCursor.pos()
        screen = QApplication.primaryScreen().availableGeometry()
        max_x = max(screen.left(), screen.right() - self.width())
        max_y = max(screen.top(), screen.bottom() - self.height())
        x = min(max(cursor.x() - self.width() / 2.0, float(screen.left())), float(max_x))
        y = min(max(cursor.y() - self.height() / 2.0, float(screen.top())), float(max_y))
        return QPointF(x, y)

    def _tick_follow(self, dt, now):
        cursor = QCursor.pos()
        target = self._follow_target()
        center_x = self._walk_x + self.width() / 2.0
        center_y = self._walk_y + self.height() / 2.0
        cursor_dist = math.hypot(cursor.x() - center_x, cursor.y() - center_y)
        target_dist = math.hypot(target.x() - self._walk_x, target.y() - self._walk_y)

        if self._follow_resting:
            # 有回差，避免在鼠标旁边反复起步/停步
            if cursor_dist > 190.0 and now >= self._pause_until:
                self._follow_resting = False
                self._is_moving = True
                self._walk_frame_pos = 0.0
            else:
                self._is_moving = False
                return

        self._target = target
        old_x, old_y = self._walk_x, self._walk_y
        arrived = self._step_towards_target(dt)
        moved = math.hypot(self._walk_x - old_x, self._walk_y - old_y)
        self._advance_frame(dt, moved)
        if arrived or cursor_dist <= 120.0 or target_dist <= 1.0:
            self._follow_resting = True
            self._is_moving = False
            self._walk_frame_pos = 0.0
            self._pause_until = now + 0.4
            return

    def _on_walk_tick(self):
        if self._physics_active:
            return
        now_ms = self._walk_clock.elapsed()
        dt = now_ms - self._walk_last_ms
        self._walk_last_ms = now_ms

        if self._dragging:
            # 拖拽时同步起点，松手后从当前位置继续走
            self._is_moving = False
            self._walk_x = float(self.x())
            self._walk_y = float(self.y())
            return
        if self._result_dialog is not None:
            # 抽名结果对话框打开时先站住，别在屏幕上来回走
            self._is_moving = False
            return
        if self._action_blocking():
            # 动作（如睡觉 / 学习）要求暂停走动时先不走路
            self._is_moving = False
            return

        # 用真实时间推进，定时器抖动不会让脚步忽快忽慢
        dt = max(0.0, min(float(dt), 100.0))
        now = time.monotonic()
        if self._walk_mode == WALK_MODE_FOLLOW:
            self._tick_follow(dt, now)
        else:
            self._tick_roam(dt, now)
        self.update()

    # ---------- 互动 ----------
    def _say(self, text, duration=4.0):
        if not self._interaction_enabled or not self.isVisible():
            return
        if self._result_dialog is not None:
            return
        self.show_bubble(text, duration)

    def _maybe_chatter(self):
        if self._sleeping or not self._chatter_enabled or not self._interaction_enabled:
            return
        if not self.isVisible() or self._dragging or self._result_dialog is not None:
            return
        if self._bubble is not None and self._bubble.isVisible():
            return
        if self._calm:
            # 安静模式：不在走路时说话，而且要闲置一阵才偶尔冒一句
            if self._is_walking or self._is_moving:
                return
            if time.monotonic() - self._last_interaction < 30:
                return
            if random.random() > 0.03:
                return
        elif random.random() > 0.16:
            return
        self._say(random.choice(CHATTER_LINES), 4.0)

    # ---------- 动作（全部由 pet_actions.json 驱动） ----------
    def _touch(self):
        """记录最近一次互动时间，用于判断要不要打瞌睡。"""
        self._last_interaction = time.monotonic()

    def _action_blocking(self) -> bool:
        """当前动作要求暂停走动时返回 True（由 JSON 的 block_walk 控制）。"""
        return bool(self._current_action_spec().get("block_walk"))

    def _on_action_finished(self):
        self._pause_until = time.monotonic() + 0.4
        self.update()

    def _maybe_sleep(self):
        if (
            self._physics_active
            or self._birthday_running
            or self._sleeping
            or not self._interaction_enabled
            or not self.isVisible()
        ):
            return
        if self._dragging or self._result_dialog is not None or self._is_walking:
            return
        if self._actions.name:
            return
        if not self._actions.has("sleep"):
            return
        threshold = CALM_SLEEP_AFTER_SECONDS if self._calm else SLEEP_AFTER_SECONDS
        if time.monotonic() - self._last_interaction < threshold:
            return
        if self._actions.play("sleep", loop=False, hold_last=True):
            self._sleeping = True
            self._say("呼…" if self._calm else "呼…好困…", 2.0 if self._calm else 2.5)

    def _wake_up(self, say=True):
        if not self._sleeping:
            return
        self._sleeping = False
        self._actions.stop()
        self._touch()
        if say:
            self._say(random.choice(WAKE_LINES), 2.5)

    def _run_action_by_id(self, action_id):
        spec = self._action_specs.get(str(action_id or ""))
        if spec is not None:
            self._run_action(spec)

    def _run_action(self, spec):
        """执行 pet_actions.json 中定义的一个动作（右键菜单动作的统一入口）。"""
        if not self._interaction_enabled or not isinstance(spec, dict):
            return
        action_id = str(spec.get("id") or "")
        self._touch()

        # 开关型动作：再点一次就结束
        if spec.get("toggle") and action_id and self._actions.name == action_id:
            self._actions.stop()
            stop_lines = spec.get("stop_say") or []
            if stop_lines:
                self._say(
                    random.choice(stop_lines),
                    float(spec.get("stop_say_seconds", 2.5)),
                )
            if spec.get("pause_walk"):
                self._check_walk_schedule()
            return

        self._wake_up(say=False)
        lines = spec.get("say") or []
        if lines:
            self._say(random.choice(lines), float(spec.get("say_seconds", 3.0)))

        if spec.get("row") is not None and int(spec.get("frames") or 0) > 0:
            self._actions.play(
                action_id,
                loop=bool(spec.get("loop")),
                duration_ms=int(spec.get("duration_ms") or 0),
                hold_last=bool(spec.get("hold_last")),
            )

        hearts = int(spec.get("hearts") or 0)
        if hearts > 0:
            self._spawn_hearts(hearts)
        jump_peak = float(spec.get("jump") or 0.0)
        if jump_peak > 0:
            self.jump(jump_peak)
        boost_seconds = float(spec.get("walk_boost_seconds") or 0.0)
        if boost_seconds > 0:
            self._walk_boost_until = time.monotonic() + boost_seconds

    def _pet_head(self):
        """中键 / 菜单的「摸摸头」：按当前外观 JSON 里的 pet_head 动作执行。"""
        self._run_action_by_id("pet_head")

    def _set_chatter(self, enabled):
        self._chatter_enabled = bool(enabled)

    def _set_calm(self, enabled):
        self._calm = bool(enabled)
        self._touch()
        if self._calm:
            self._say("嗯，我安静一点～", 2.5)
        else:
            self._say("好耶，活泼起来！", 2.5)
        self.update()

    # ---------- 庆祝生日 ----------
    def _celebrate_birthday(self):
        """右键菜单「庆祝生日」：彩带、气球、蛋糕蜡烛与祝福气泡。"""
        if not self._interaction_enabled:
            return
        self._wake_up(say=False)
        self._touch()
        if self._physics_active:
            self._cancel_physics()
        self._stop_walking()
        self._birthday.start()
        self._birthday_running = True
        self._run_action_by_id("wave")
        self._spawn_hearts(7)
        self.jump(18.0, 0.7)
        self.show_bubble("生日快乐！🎂 愿你每天都开开心心、愿望成真～", 5.5)
        self.update()

    def _begin_leg(self):
        """立刻迈出下一步：漫步先抽一个目标点，跟随则直接追鼠标。"""
        self._walk_frame_pos = 0.0
        self._is_moving = True
        if self._walk_mode != WALK_MODE_FOLLOW:
            self._target = self._pick_roam_target()

    def _set_walk_mode(self, mode):
        self._wake_up(say=False)
        self._touch()
        if mode == WALK_MODE_STILL:
            self._cancel_physics()
        if mode != WALK_MODE_STILL and self._current_action_spec().get("pause_walk"):
            self._actions.stop()
        self._walk_mode = mode
        self._follow_resting = False
        self._target = None
        self._pause_until = 0.0
        if mode == WALK_MODE_STILL:
            self._stop_walking()
            self._say("那我就在这儿待着～", 2.5)
            return
        if mode == WALK_MODE_FOLLOW:
            self._say("要跟着你啦～", 2.5)
        self._check_walk_schedule()
        if self._is_walking:
            self._begin_leg()

    def _walk_now(self):
        self._wake_up(say=False)
        self._touch()
        if self._physics_active:
            self._cancel_physics()
        if self._current_action_spec().get("pause_walk"):
            self._actions.stop()
        if self._walk_mode == WALK_MODE_STILL:
            self._walk_mode = WALK_MODE_ROAM
        self._walk_override_until = time.monotonic() + 60.0
        self._check_walk_schedule()
        if self._is_walking:
            self._begin_leg()
        self._say("走两步～", 2.5)

    def _finish_drag(self, throw_velocity=None):
        self._touch()
        screen = QApplication.primaryScreen().availableGeometry()
        self._walk_x = float(self.x())
        self._walk_y = float(self.y())
        self._sync_position(screen)
        self._target = None
        self._is_moving = False
        self._pause_until = time.monotonic() + 0.6
        if self._physics_enabled:
            vx, vy = throw_velocity or (0.0, 0.0)
            self._start_physics(vx, vy)
        now = time.monotonic()
        if now >= self._drop_cooldown_until and random.random() < 0.35:
            self._drop_cooldown_until = now + 30.0
            self._say(random.choice(DROP_LINES), 3.0)

    # ---------- 物理引擎：拖拽速度、抛掷、重力与反弹 ----------
    def _record_drag_sample(self, now, pos):
        """记录最近一小段时间的鼠标轨迹，松手时据此估算抛掷速度。"""
        self._drag_samples.append((now, float(pos.x()), float(pos.y())))
        cutoff = now - 0.12
        while len(self._drag_samples) > 2 and self._drag_samples[0][0] < cutoff:
            self._drag_samples.pop(0)
        if len(self._drag_samples) > 14:
            del self._drag_samples[:-14]

    def _drag_release_velocity(self):
        """返回松手瞬间的 (vx, vy)，单位像素/秒；鼠标停住后再松手则为 0。"""
        if len(self._drag_samples) < 2:
            return 0.0, 0.0
        now = time.monotonic()
        newest = self._drag_samples[-1]
        if now - newest[0] > 0.08:
            return 0.0, 0.0
        cutoff = now - 0.12
        samples = [s for s in self._drag_samples if s[0] >= cutoff]
        if len(samples) < 2:
            return 0.0, 0.0
        first, last = samples[0], samples[-1]
        dt = last[0] - first[0]
        if dt <= 0.004:
            return 0.0, 0.0
        vx = (last[1] - first[1]) / dt
        vy = (last[2] - first[2]) / dt
        speed = math.hypot(vx, vy)
        if speed < 35.0:
            return 0.0, 0.0
        max_speed = 2600.0
        if speed > max_speed:
            scale = max_speed / speed
            vx *= scale
            vy *= scale
        return vx, vy

    def _start_physics(self, vx=0.0, vy=0.0):
        """松手后让桌宠成为刚体：继承抛掷速度，受重力并在屏幕边缘反弹。"""
        if not self._physics_enabled:
            return
        self._stop_walking()
        self._is_moving = False
        screen = QApplication.primaryScreen().availableGeometry()
        self._walk_x = float(self.x())
        self._walk_y = float(self.y())
        self._sync_position(screen)

        world = PhysicsWorld(
            screen.left(), screen.top(), screen.right(), screen.bottom(),
            gravity=self._physics_gravity,
        )
        body = PhysicsBody(
            self._walk_x, self._walk_y, self.width(), self.height(),
            vx=vx, vy=vy,
            restitution=self._physics_restitution,
            gravity_scale=1.0,
            air_drag=self._physics_air_drag,
            friction=self._physics_friction,
        )
        world.add_body(body)
        self._physics_world = world
        self._physics_body = body
        self._physics_active = True
        self._target = None
        self._physics_clock.start()
        self._physics_last_ms = 0
        self._physics_timer.start()
        self.update()

    def _on_physics_tick(self):
        if (
            not self._physics_active
            or self._physics_body is None
            or self._physics_world is None
        ):
            self._physics_timer.stop()
            return
        now_ms = self._physics_clock.elapsed()
        dt = max(0.0, min((now_ms - self._physics_last_ms) / 1000.0, 0.1))
        self._physics_last_ms = now_ms

        screen = QApplication.primaryScreen().availableGeometry()
        body = self._physics_body
        world = self._physics_world
        world.set_bounds(screen.left(), screen.top(), screen.right(), screen.bottom())
        if dt > 0.0:
            world.step(dt)

        # 横向速度决定面向，抛出去时不会一直保持旧朝向
        if abs(body.vx) > 35.0:
            self._facing = 1 if body.vx > 0 else -1
        self._walk_x = float(body.x)
        self._walk_y = float(body.y)
        self._sync_position(screen)
        body.x = self._walk_x
        body.y = self._walk_y
        self.update()
        if body.sleeping:
            self._end_physics()

    def _end_physics(self):
        """刚体静止后回到桌宠原本的散步时间表。"""
        self._physics_timer.stop()
        self._physics_active = False
        self._physics_world = None
        self._physics_body = None
        self._walk_x = float(self.x())
        self._walk_y = float(self.y())
        self._target = None
        self._is_moving = False
        self._pause_until = time.monotonic() + 0.35
        self._walk_frame_pos = 0.0
        self.update()
        if self._interaction_enabled and not self._dragging:
            self._check_walk_schedule()

    def _cancel_physics(self):
        """立即停止物理（开始拖拽、隐藏、禁用交互或退出时调用）。"""
        self._physics_timer.stop()
        self._physics_active = False
        self._physics_world = None
        self._physics_body = None
        self._walk_x = float(self.x())
        self._walk_y = float(self.y())

    def _set_physics_enabled(self, enabled):
        was_active = self._physics_active
        self._physics_enabled = bool(enabled)
        if not self._physics_enabled:
            self._cancel_physics()
            if was_active and self._interaction_enabled:
                self._check_walk_schedule()
        try:
            cfg = load_pet_config()
            physics = cfg.get("physics")
            if not isinstance(physics, dict):
                physics = {}
                cfg["physics"] = physics
            physics["enabled"] = bool(enabled)
            if not save_pet_config(cfg):
                logger.warning("保存物理引擎开关失败")
        except Exception:
            logger.exception("保存物理引擎开关失败")
        if self._interaction_enabled:
            self._say(
                "物理引擎已开启，拖我起来抛一抛吧～" if enabled else "物理引擎已关闭～",
                2.5,
            )
        self.update()

    # ---------- 特效：跳跃 / 爱心 ----------
    def jump(self, peak=16.0, duration=0.55):
        self._jump_started = time.monotonic()
        self._jump_peak = float(peak)
        self._jump_duration = max(0.15, float(duration))
        self._fx_timer.start()
        self.update()

    def _jump_offset(self) -> int:
        if self._jump_started is None:
            return 0
        progress = (time.monotonic() - self._jump_started) / self._jump_duration
        if progress >= 1.0:
            self._jump_started = None
            return 0
        # 抛物线：起跳-最高点-落下
        return -int(round(self._jump_peak * 4.0 * progress * (1.0 - progress)))

    def _spawn_hearts(self, count=5):
        now = time.monotonic()
        width, height = self.width(), self.height()
        for _ in range(count):
            self._hearts.append({
                "x": width * random.uniform(0.34, 0.66),
                "y": height * random.uniform(0.18, 0.36),
                "vx": random.uniform(-16.0, 16.0),
                "vy": random.uniform(-48.0, -30.0),
                "born": now,
                "life": random.uniform(0.9, 1.4),
                "scale": random.uniform(4.5, 7.5),
            })
        self._fx_timer.start()
        self.update()

    def _on_fx_tick(self):
        now = time.monotonic()
        if self._hearts:
            self._hearts = [h for h in self._hearts if now - h["born"] < h["life"]]
        if self._jump_started is not None and now - self._jump_started >= self._jump_duration:
            self._jump_started = None
        if self._birthday_running and not self._birthday.is_active(now):
            self._birthday_running = False
            self._check_walk_schedule()
        self.update()
        if (
            self._jump_started is None
            and not self._hearts
            and not self._birthday.is_active(now)
        ):
            self._fx_timer.stop()

    def _paint_hearts(self, painter):
        if not self._hearts:
            return
        now = time.monotonic()
        painter.save()
        painter.setPen(Qt.NoPen)
        for heart in self._hearts:
            progress = (now - heart["born"]) / heart["life"]
            if progress >= 1.0:
                continue
            x = heart["x"] + heart["vx"] * progress + math.sin(progress * 9.0) * 3.0
            y = heart["y"] + heart["vy"] * progress
            scale = heart["scale"] * (0.7 + 0.5 * progress)
            painter.setOpacity(1.0 - progress)
            painter.setBrush(QColor(255, 108, 142))
            path = QPainterPath()
            path.moveTo(x, y + 0.35 * scale)
            path.cubicTo(
                x - 0.9 * scale, y - 0.35 * scale,
                x - 0.45 * scale, y - 1.05 * scale,
                x, y - 0.45 * scale,
            )
            path.cubicTo(
                x + 0.45 * scale, y - 1.05 * scale,
                x + 0.9 * scale, y - 0.35 * scale,
                x, y + 0.35 * scale,
            )
            painter.drawPath(path)
        painter.restore()

    # ---------- 行走绘制 ----------
    @staticmethod
    def _calc_pet_size() -> int:
        try:
            geo = QApplication.primaryScreen().availableGeometry()
            short_side = min(geo.width(), geo.height())
            size = int(short_side * PET_SIZE_RATIO)
        except Exception:
            size = 160
        return max(PET_SIZE_MIN, min(PET_SIZE_MAX, size))

    def _place_default(self, position=None):
        try:
            geo = QApplication.primaryScreen().availableGeometry()
            if position is not None:
                max_x = max(geo.left(), geo.right() - self.width())
                max_y = max(geo.top(), geo.bottom() - self.height())
                self.move(
                    min(max(int(position.x()), geo.left()), max_x),
                    min(max(int(position.y()), geo.top()), max_y),
                )
            else:
                self.move(
                    geo.right() - self.width() - 40,
                    geo.bottom() - self.height() - 70,
                )
        except Exception:
            if position is not None:
                self.move(int(position.x()), int(position.y()))
            else:
                self.move(200, 200)
        self._walk_x = float(self.x())
        self._walk_y = float(self.y())

    def moveEvent(self, event):
        super().moveEvent(event)
        if self._bubble and self._bubble.isVisible():
            self._bubble.update_position()

    def showEvent(self, event):
        super().showEvent(event)
        self._walk_x = float(self.x())
        self._walk_y = float(self.y())
        QTimer.singleShot(0, self._check_walk_schedule)

    def _on_anim(self):
        self._phase += 0.10
        if self._phase > math.pi * 2:
            self._phase -= math.pi * 2
        self._track_cursor()
        self.update()

    def _track_cursor(self):
        """空闲时面朝鼠标；悬停一会儿会打个招呼。"""
        if not self._interaction_enabled or self._dragging or self._result_dialog is not None:
            self._hover_started = None
            return

        cursor = QCursor.pos()
        inside = self.rect().contains(self.mapFromGlobal(cursor))
        now = time.monotonic()

        if inside:
            if self._hover_started is None:
                self._hover_started = now
            elif self._sleeping and now - self._hover_started >= (1.2 if self._calm else 0.6):
                # 睡着了被盯着看一会儿就会醒
                self._hover_started = None
                self._hover_cooldown_until = now + 45.0
                self._wake_up(say=True)
            elif now - self._hover_started >= (1.8 if self._calm else 1.2) and now >= self._hover_cooldown_until:
                self._hover_started = None
                self._hover_cooldown_until = now + (180.0 if self._calm else 45.0)
                if not self._calm and not self._is_walking and not self._actions.name:
                    self._actions.play("wave", loop=False)
                    self._touch()
                    self._say(random.choice(HOVER_LINES), 3.0)
                else:
                    self._say(random.choice(HOVER_LINES), 3.0)
        else:
            self._hover_started = None

        if self._is_walking and self._is_moving:
            return
        center = self.mapToGlobal(self.rect().center())
        if cursor.x() < center.x() - 12:
            facing = -1
        elif cursor.x() > center.x() + 12:
            facing = 1
        else:
            facing = self._facing
        if facing != self._facing:
            self._facing = facing
            self.update()

    def _walk_bob(self):
        """按步态相位做上下起伏：每轮循环两次，左右脚各一次。"""
        if self._bob_px <= 0 or self._walk_frame_count <= 0:
            return 0
        phase = (self._walk_frame_pos % self._walk_frame_count) / self._walk_frame_count
        wave = 0.5 - 0.5 * math.cos(2.0 * math.pi * self._bob_count * phase)
        return int(round(-self._bob_px * wave))

    def _walk_target_rect(self, offset):
        """按 KeepAspectRatio 把单帧铺到窗口里，居中并叠加起伏。"""
        frame_w, frame_h = self._walk_frame_size
        if frame_w <= 0 or frame_h <= 0:
            return QRect(0, 0, 0, 0)
        scale = min(self.width() / frame_w, self.height() / frame_h)
        width = max(1, int(round(frame_w * scale)))
        height = max(1, int(round(frame_h * scale)))
        return QRect(
            (self.width() - width) // 2,
            (self.height() - height) // 2 + offset,
            width,
            height,
        )

    def _paint_walk_frame(self, painter, index, offset):
        if self._walk_frame_count <= 0:
            return
        index %= self._walk_frame_count
        frames = self._walk_frames
        mirror = self._facing > 0
        if mirror and self._walk_right_frames:
            # 新宠物自带朝右的行走行，直接用原画，不再镜像
            frames = self._walk_right_frames
            mirror = False
        target = self._walk_target_rect(offset)

        painter.save()
        if mirror:  # 只有朝左的行走行时，向右走才水平镜像
            painter.translate(self.width(), 0)
            painter.scale(-1, 1)

        pixmap = frames[index % len(frames)]
        if not pixmap.isNull():
            painter.drawPixmap(target, pixmap, pixmap.rect())
        painter.restore()

    def _paint_walking(self, painter, offset):
        count = self._walk_frame_count
        if count <= 0:
            return
        self._paint_walk_frame(painter, int(self._walk_frame_pos), offset)

    def _draw_action_frame(self, painter, frame, offset):
        """画当前外观动作表（pet_actions.json 中定义的第 row 行）里的动作帧。"""
        if frame is None or frame.isNull():
            return
        target = self._walk_target_rect(offset)
        painter.save()
        if self._facing > 0:
            painter.translate(self.width(), 0)
            painter.scale(-1, 1)
        painter.drawPixmap(target, frame, frame.rect())
        painter.restore()

    def _paint_idle(self, painter, offset):
        # 有动作帧时用动作表里的待机帧（会眨眼、轻微晃动）
        frames = self._action_frames.get("idle") if self._action_frames else None
        if frames:
            interval = CALM_IDLE_FRAME_SECONDS if self._calm else ACTIVE_IDLE_FRAME_SECONDS
            index = int(time.monotonic() / interval) % len(frames)
            self._draw_action_frame(painter, frames[index], offset)
            return

        # 动作表与待机帧都缺失时，退回外观配置的可选静态图
        if self.pixmap.isNull():
            painter.drawText(self.rect(), Qt.AlignCenter, "图片缺失")
            return
        scaled_pixmap = self.pixmap.scaled(
            self.width(), self.height(),
            Qt.KeepAspectRatio, Qt.SmoothTransformation,
        )
        x = (self.width() - scaled_pixmap.width()) // 2
        y = (self.height() - scaled_pixmap.height()) // 2 + offset

        painter.save()
        if self._facing > 0:
            painter.translate(self.width(), 0)
            painter.scale(-1, 1)
        painter.drawPixmap(x, y, scaled_pixmap)
        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        # 气球与彩旗在桌宠身后；彩带和蛋糕在桌宠身前（由 pet_birthday 绘制）
        self._birthday.paint_backdrop(painter, self.width(), self.height())

        offset = self._jump_offset()
        action_frame = self._actions.current()
        if self._actions.name and action_frame is not None:
            # 有动作正在播放时优先显示动作帧（睡觉 / 学习 / 招手等）
            if self._actions.name == "sleep":
                offset += int(math.sin(self._phase) * (1 if self._calm else 2))  # 睡着后轻轻呼吸
            self._draw_action_frame(painter, action_frame, offset)
        elif self._is_walking and self._walk_frame_count:
            if self._is_moving:
                offset += self._walk_bob()
                self._paint_walking(painter, offset)
            else:
                # 走路中途的小憩：用待机动作，避免和躺着的 pet.png 来回跳变
                offset += int(math.sin(self._phase) * (1 if self._calm else 2))
                self._paint_idle(painter, offset)
        else:
            offset += int(math.sin(self._phase) * (1 if self._calm else 4))
            self._paint_idle(painter, offset)
        self._paint_hearts(painter)
        self._birthday.paint(painter, self.width(), self.height())

        painter.end()

    # ---------- 气泡 / 提醒 ----------
    def _check_reminders(self):
        if not self._interaction_enabled:
            return
        try:
            reminders = load_pet_config().get("reminders") or []
        except Exception:
            return

        now = datetime.datetime.now()
        current_time = now.strftime("%H:%M")

        if self._last_day != now.day:
            self._last_day = now.day
            self._last_triggered.clear()

        for item in reminders:
            text = item.get("text")
            duration = item.get("duration", 5)
            start_time = item.get("start")
            end_time = item.get("end")
            exact_time = item.get("time")

            trigger_key = f"{text}_{start_time}_{end_time}_{exact_time}"
            if trigger_key in self._last_triggered:
                continue

            matched = False
            if start_time and end_time:
                if start_time <= end_time:
                    if start_time <= current_time <= end_time:
                        matched = True
                else:
                    if current_time >= start_time or current_time <= end_time:
                        matched = True
            elif exact_time:
                if exact_time == current_time:
                    matched = True

            if matched:
                self._last_triggered.add(trigger_key)
                self.show_bubble(text, duration)
                break

    def show_bubble(self, text, duration=5):
        if self._bubble:
            self._bubble.close()
        try:
            seconds = max(1, int(float(duration)))
        except (TypeError, ValueError):
            seconds = 5
        self._bubble = SpeechBubble(text, self, seconds)
        self._bubble.show_bubble()

    # ---------- 鼠标 / 菜单 ----------
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._wake_up(say=False)
            self._touch()
            if self._physics_active:
                self._cancel_physics()
            self._drag_samples = []
            self._record_drag_sample(time.monotonic(), event.globalPos())
            self._press_pos = event.globalPos()
            self._drag_offset = self.pos()
            self._dragging = False

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.LeftButton) or self._press_pos is None:
            return
        self._record_drag_sample(time.monotonic(), event.globalPos())
        delta = event.globalPos() - self._press_pos
        if not self._dragging and delta.manhattanLength() > 6:
            self._dragging = True
        if self._dragging and self._drag_offset is not None:
            self.move(self._drag_offset + delta)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            if self.rect().contains(event.pos()):
                self._pet_head()
            return
        if event.button() != Qt.LeftButton:
            return
        was_drag = self._dragging
        velocity = self._drag_release_velocity() if was_drag else (0.0, 0.0)
        self._drag_samples = []
        self._press_pos = None
        self._drag_offset = None
        self._dragging = False
        if was_drag:
            self._finish_drag(velocity)
            return
        if self.rect().contains(event.pos()):
            self._on_click()

    def contextMenuEvent(self, event):
        self._wake_up(say=False)
        self._touch()
        menu = self._build_context_menu()
        menu.exec_(event.globalPos())
        menu.deleteLater()

    def _build_context_menu(self):
        self._reload_appearance_config()
        menu = QMenu()
        apply_menu_style(menu)
        enabled = self._interaction_enabled

        act_draw = QAction("🎲  随机抽取一次", menu)
        act_draw.setEnabled(enabled)
        act_draw.triggered.connect(self._do_draw)
        menu.addAction(act_draw)

        act_birthday = QAction("🎂  庆祝生日", menu)
        act_birthday.setEnabled(enabled)
        act_birthday.triggered.connect(self._celebrate_birthday)
        menu.addAction(act_birthday)

        menu.addSeparator()

        # 动作菜单项全部来自 pet_actions.json 中当前外观的 actions（带 menu_label 的项）
        for spec in (self._appearance or {}).get("actions") or []:
            label = str(spec.get("menu_label") or "").strip()
            if not label:
                continue
            if (
                spec.get("toggle")
                and self._actions.name == spec.get("id")
                and spec.get("menu_active_label")
            ):
                label = str(spec.get("menu_active_label"))
            act = QAction(label, menu)
            act.setEnabled(enabled)
            act.triggered.connect(lambda _checked=False, s=spec: self._run_action(s))
            menu.addAction(act)

        menu.addSeparator()

        roam_menu = menu.addMenu("🧭  散步方式")
        apply_menu_style(roam_menu)
        roam_menu.setEnabled(enabled)
        group = QActionGroup(menu)
        group.setExclusive(True)
        for text, mode in (
            ("自由散步（全屏乱逛）", WALK_MODE_ROAM),
            ("跟着鼠标走", WALK_MODE_FOLLOW),
            ("原地待机", WALK_MODE_STILL),
        ):
            act = QAction(text, menu)
            act.setCheckable(True)
            act.setChecked(self._walk_mode == mode)
            act.setEnabled(enabled)
            act.triggered.connect(lambda _checked=False, m=mode: self._set_walk_mode(m))
            group.addAction(act)
            roam_menu.addAction(act)

        act_now = QAction("🚶  现在就走走（60 秒）", menu)
        act_now.setEnabled(enabled)
        act_now.triggered.connect(self._walk_now)
        roam_menu.addAction(act_now)

        act_talk = QAction("💬  随机说话", menu)
        act_talk.setCheckable(True)
        act_talk.setChecked(self._chatter_enabled)
        act_talk.setEnabled(enabled)
        act_talk.toggled.connect(self._set_chatter)
        menu.addAction(act_talk)

        act_calm = QAction("🌙  安静模式", menu)
        act_calm.setCheckable(True)
        act_calm.setChecked(self._calm)
        act_calm.setEnabled(enabled)
        act_calm.toggled.connect(self._set_calm)
        menu.addAction(act_calm)

        act_physics = QAction("🧲  物理引擎（重力 / 抛掷）", menu)
        act_physics.setCheckable(True)
        act_physics.setChecked(self._physics_enabled)
        act_physics.setEnabled(enabled)
        act_physics.triggered.connect(self._set_physics_enabled)
        menu.addAction(act_physics)

        # 外观切换（外观列表来自 pet_actions.json）
        appearances = (self._appearance_config or {}).get("appearances") or []
        if appearances:
            appearance_menu = menu.addMenu("🎭  外观")
            apply_menu_style(appearance_menu)
            appearance_group = QActionGroup(menu)
            appearance_group.setExclusive(True)
            current_appearance_id = (self._appearance or {}).get("id")
            for appearance in appearances:
                appearance_id = appearance.get("id")
                act = QAction(str(appearance.get("name") or appearance_id), menu)
                act.setCheckable(True)
                act.setChecked(appearance_id == current_appearance_id)
                act.triggered.connect(
                    lambda _checked=False, a=appearance_id: self._switch_appearance(a)
                )
                appearance_group.addAction(act)
                appearance_menu.addAction(act)

        menu.addSeparator()

        act_toggle = QAction(
            "🔒  禁用交互" if enabled else "🔓  启用交互", menu
        )
        act_toggle.triggered.connect(self._toggle_interaction)
        menu.addAction(act_toggle)

        act_auto = QAction("🚀  开机自启", menu)
        act_auto.setCheckable(True)
        act_auto.setChecked(is_autostart_enabled())
        act_auto.triggered.connect(self._toggle_autostart)
        menu.addAction(act_auto)

        menu.addSeparator()

        act_show = QAction("🪟  显示点名器", menu)
        act_show.triggered.connect(self._show_main)
        menu.addAction(act_show)

        act_clone = QAction("🧬  克隆桌宠", menu)
        act_clone.triggered.connect(self._clone_self)
        menu.addAction(act_clone)

        act_hide = QAction("🙈  隐藏桌宠", menu)
        act_hide.triggered.connect(self._hide_pet)
        menu.addAction(act_hide)

        menu.addSeparator()

        if self.is_clone:
            # 克隆体的最后一项固定为删除自己，不能从克隆体退出整个程序。
            act_delete = QAction("删除此克隆体", menu)
            act_delete.triggered.connect(self._delete_this_clone)
            menu.addAction(act_delete)
        else:
            act_quit = QAction("❌  退出程序", menu)
            act_quit.triggered.connect(self._quit)
            menu.addAction(act_quit)

        return menu

    # ---------- 行为 ----------
    def _on_click(self):
        if not self._interaction_enabled:
            return
        self._do_draw()
        # 若点击打断了正在下落的物理状态，抽完这一次后按原时间表恢复散步
        self._check_walk_schedule()

    def _ensure_result_dialog(self):
        """取结果对话框（没有就创建）；对话框非模态，关闭前可以反复复用。"""
        if self._result_dialog is not None:
            return self._result_dialog
        dialog = PetResultDialog()
        dialog.draw_requested.connect(self._do_draw)
        dialog.finished.connect(self._on_result_dialog_closed)
        self._result_dialog = dialog
        return dialog

    def _on_result_dialog_closed(self, *_args):
        if self.sender() is self._result_dialog:
            self._result_dialog = None
        self._pause_until = time.monotonic() + 0.4

    def _do_draw(self):
        self._wake_up(say=False)
        self._touch()
        self._actions.stop()
        try:
            names, plugin_name = self.owner.quick_pick(1)
        except Exception as e:
            QMessageBox.critical(None, "抽取失败", f"{type(e).__name__}: {e}")
            return

        msg = None
        if not names:
            if not self.owner.records:
                msg = "名单还是空的，先去「名单管理」里添加吧～"
            else:
                msg = "当前所有候选人的权重都是 0，无法抽取。"

        # 不阻塞事件循环：对话框弹出后还能点桌宠、点「再抽一次」继续抽；结果在原窗口刷新
        dialog = self._ensure_result_dialog()
        dialog.set_result(names, plugin_name, msg)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        self._pause_until = time.monotonic() + 0.4

    def _hide_pet(self):
        """隐藏桌宠到系统托盘（原始桌宠与克隆体一起隐藏）。"""
        hide_all = getattr(self.owner, "hide_all_pets", None)
        if callable(hide_all):
            return hide_all()
        self.hide_all_ui()
        self.hide()
        return None

    def hide_all_ui(self):
        self._wake_up(say=False)
        self._actions.stop()
        self._stop_walking()
        self._cancel_physics()
        self._birthday.stop()
        self._birthday_running = False
        if self._bubble:
            self._bubble.close()
            self._bubble = None
        if self._result_dialog:
            self._result_dialog.reject()
            self._result_dialog = None

    def _show_main(self):
        self.hide_all_ui()
        self.hide()
        self.owner.show()
        self.owner.raise_()
        self.owner.activateWindow()

    def _toggle_interaction(self):
        self._interaction_enabled = not self._interaction_enabled
        self.setWindowOpacity(1.0 if self._interaction_enabled else 0.55)
        self.setToolTip(
            "左键抽人｜中键摸摸头｜右键菜单"
            if self._interaction_enabled
            else "交互已禁用（右键可重新启用）"
        )
        if not self._interaction_enabled:
            if self._bubble:
                self._bubble.close()
            self._hearts = []
            self._jump_started = None
            self._birthday.stop()
            self._birthday_running = False
            self._fx_timer.stop()
            self._wake_up(say=False)
            self._actions.stop()
            self._stop_walking()
            self._cancel_physics()
            self.update()
        else:
            self._touch()
            self._check_walk_schedule()

    def _toggle_autostart(self, checked: bool):
        ok = set_autostart(checked)

        # 勾选状态以真实结果为准（失败时不要显示成已开启/已关闭）
        action = self.sender()
        if isinstance(action, QAction):
            action.setChecked(is_autostart_enabled())

        if ok or os.name != "nt":
            return

        message = "设置开机自启失败（可能被安全软件拦截）。"
        detail = last_error()
        if detail:
            message += f"\n\n详细信息：{detail}"
        message += (
            "\n\n可尝试：\n"
            "1. 右键以管理员身份运行本程序后再开启；\n"
            "2. 把程序目录加入安全软件白名单；\n"
            "3. 点击“打开启动文件夹”，把程序（或快捷方式）拖进去。"
        )

        box = QMessageBox(self)
        box.setWindowTitle("提示")
        box.setIcon(QMessageBox.Warning)
        box.setText(message)
        open_btn = box.addButton("打开启动文件夹", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec_()
        if box.clickedButton() is open_btn:
            from ..autostart import open_startup_folder
            open_startup_folder()

    def _clone_self(self):
        """菜单「克隆桌宠」：由主窗口登记并显示一个同外观的独立桌宠。"""
        create_clone = getattr(self.owner, "create_pet_clone", None)
        if not callable(create_clone):
            return None
        return create_clone(self)

    def _delete_this_clone(self):
        """克隆体菜单最后一项：只删除当前克隆体，不影响原始桌宠和程序。"""
        if not self.is_clone:
            return False
        self.hide_all_ui()
        remove_clone = getattr(self.owner, "remove_pet_clone", None)
        if callable(remove_clone):
            return remove_clone(self)
        self.close()
        self.deleteLater()
        return True

    def _quit(self):
        self.owner.shutdown_app()

    def closeEvent(self, event):
        for timer in (
            self._anim, self._reminder_timer, self._walk_timer,
            self._schedule_timer, self._fx_timer, self._chatter_timer,
            self._sleep_timer, self._physics_timer,
        ):
            if timer.isActive():
                timer.stop()
        self._birthday.stop()
        self._birthday_running = False
        self._actions.stop()
        if self._bubble:
            self._bubble.close()
            self._bubble = None
        if self._result_dialog is not None:
            try:
                self._result_dialog.close()
            except Exception:
                pass
            self._result_dialog = None
        super().closeEvent(event)
