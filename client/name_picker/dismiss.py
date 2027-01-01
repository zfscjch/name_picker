# -*- coding: utf-8 -*-
"""防拖堂：检测下课时间与演示软件进程（WPS 演示 / PowerPoint 等），
在下课后按配置执行“防拖堂行为”。

- 下课时间按星期分组：group_a = 周一/周三/周五/周六，group_b = 周二/周四；
  每个分组有自己的 times 列表，days 中的星期才生效；
  未出现在任何分组的星期（当前为周日）不触发。
- 也可按学科触发：subject_schedule.json 用
  {"学科": [{"weekday": "Mon", "time": "HH:MM-HH:MM"}, ...]}
  记录各学科在周几、每节课的上课/下课时间；dismiss_config.json 的
  subject_dismiss_enabled 列出在下课时启用防拖堂的学科（可多选）。
  勾选了学科后只按课程表触发，按星期分组的时间不再生效。
- 一天内多个时间点，每个时间点独立触发一次（同一分钟的多个来源只触发
  一次）；跨天自动重置。
- 下课后可延迟 N 分钟再弹出防拖堂页面；延迟期间（窗口尚未激活）按
  Ctrl+Shift+C 可取消本次弹窗。
- 下课后的默认行为三选一（settings_dialog / dismiss_config.json 的 behavior）：
    window —— 弹出全屏“保持安静”页面；
    bsod   —— 模拟 Windows 蓝屏；
    wer    —— 模拟进程异常，弹出“Windows 正在向 Microsoft 报告问题”。
  kill_presentation_processes 控制是否结束演示进程（默认开启）：
    window / bsod 在关闭界面后结束；wer 在弹出时结束。
- draw_animation_enabled 是主窗口抽取动画开关（默认开启），存放在同一份
  dismiss_config.json；仅影响主窗口抽取，桌宠快捷抽取不播放该动画。
"""
import json
import logging
import os
import random
import subprocess
from datetime import datetime, time as dtime

from PyQt5.QtCore import (
    QEasingCurve, QObject, QPropertyAnimation, QRectF, QTimer, Qt,
)
from PyQt5.QtGui import QColor, QFont, QKeySequence, QPainter
from PyQt5.QtWidgets import (
    QApplication, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
    QProgressBar, QPushButton, QShortcut, QVBoxLayout, QWidget,
)

from .hotkey import HotkeyListener, DEFAULT_HOTKEY, DEFAULT_CANCEL_HOTKEY
from .config import ui_path
from .widgets.pet_actions import ActionFish

DISMISS_CONFIG_PATH = ui_path("dismiss_config.json")
# 课程表：{"学科": [{"weekday": "Mon", "time": "HH:MM-HH:MM"}, ...]}
SUBJECT_SCHEDULE_PATH = ui_path("subject_schedule.json")

DEFAULT_PRESENTATION_PROCESSES = ["wpp.exe", "POWERPNT.EXE"]

logger = logging.getLogger(__name__)

# 下课后的默认行为
BEHAVIOR_WINDOW = "window"      # 全屏“保持安静”页面
BEHAVIOR_BSOD = "bsod"          # 模拟 Windows 蓝屏
BEHAVIOR_WER = "wer"            # 模拟进程异常 + “正在向 Microsoft 报告问题”
VALID_BEHAVIORS = (BEHAVIOR_WINDOW, BEHAVIOR_BSOD, BEHAVIOR_WER)
DEFAULT_BEHAVIOR = BEHAVIOR_WINDOW

# 下课后延迟多少分钟再显示防拖堂页面（0 = 立即）
DEFAULT_DELAY_MINUTES = 0
MAX_DELAY_MINUTES = 120

# 防拖堂界面关闭后是否结束演示进程（WER 在弹出时结束）
DEFAULT_KILL_PRESENTATION_PROCESSES = True

# 主窗口抽取时是否播放抽卡翻牌动画（桌宠快捷抽取不经过该开关）
DEFAULT_DRAW_ANIMATION_ENABLED = True

# 取消快捷键（延迟等待期间取消防拖堂弹窗），固定为 Ctrl+Shift+C
CANCEL_HOTKEY = DEFAULT_CANCEL_HOTKEY

# 分组默认值（星期：0=周一 ... 6=周日）
DEFAULT_DISMISS_GROUPS = {
    "group_a": {
        "label": "周一 / 周三 / 周五 / 周六",
        "days": [0, 2, 4, 5],
        "times": ["08:40", "09:30", "10:30", "11:20",
                  "14:30", "15:20", "16:10", "17:00"],
    },
    "group_b": {
        "label": "周二 / 周四",
        "days": [1, 3],
        "times": ["08:40", "09:30", "10:30", "11:20",
                  "14:30", "15:20", "16:10", "17:00"],
    },
}

DEFAULT_DISMISS_CONFIG = {
    "enabled": True,
    "dismiss_times": DEFAULT_DISMISS_GROUPS,
    "check_interval_seconds": 3,
    "presentation_processes": list(DEFAULT_PRESENTATION_PROCESSES),
    "silence_title": "保持安静",
    "silence_hint": "上课已结束，请保持安静\n按 Esc 或 Ctrl+W 关闭本窗口",
    "hotkey": DEFAULT_HOTKEY,        # 手动弹出防拖堂页面的快捷键
    "behavior": DEFAULT_BEHAVIOR,    # 下课后的默认行为：window / bsod / wer
    "delay_minutes": DEFAULT_DELAY_MINUTES,  # 下课后延迟多少分钟再显示
    "subject_dismiss_enabled": [],   # 下课时启用防拖堂的学科（需出现在课程表中）
    "kill_presentation_processes": DEFAULT_KILL_PRESENTATION_PROCESSES,
    "draw_animation_enabled": DEFAULT_DRAW_ANIMATION_ENABLED,
}

STARTUP_GRACE_SECONDS = 300


# ---------- 分组工具 ----------
def _normalize_times(raw) -> list:
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x).strip()]


def _normalize_days(raw) -> list:
    if not isinstance(raw, list):
        return []
    days = []
    for x in raw:
        try:
            d = int(x)
        except (TypeError, ValueError):
            continue
        if 0 <= d <= 6 and d not in days:
            days.append(d)
    days.sort()
    return days


def _deep_copy_groups(groups: dict) -> dict:
    result = {}
    for k, v in groups.items():
        result[k] = {
            "label": str(v.get("label", "")),
            "days": list(v.get("days", [])),
            "times": list(v.get("times", [])),
        }
    return result


def _as_bool(value, default: bool = False) -> bool:
    """把 JSON 里的 true/false（也兼容 "true"/"false"/1/0 等）转成 bool。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in ("1", "true", "yes", "on"):
            return True
        if raw in ("0", "false", "no", "off", ""):
            return False
    return default


# ---------- 配置读写 ----------
def default_dismiss_config() -> dict:
    """返回一份全新的默认防拖堂配置。"""
    return {
        "enabled": DEFAULT_DISMISS_CONFIG["enabled"],
        "dismiss_times": _deep_copy_groups(DEFAULT_DISMISS_GROUPS),
        "check_interval_seconds": DEFAULT_DISMISS_CONFIG["check_interval_seconds"],
        "presentation_processes": list(DEFAULT_PRESENTATION_PROCESSES),
        "silence_title": DEFAULT_DISMISS_CONFIG["silence_title"],
        "silence_hint": DEFAULT_DISMISS_CONFIG["silence_hint"],
        "hotkey": DEFAULT_HOTKEY,
        "behavior": DEFAULT_BEHAVIOR,
        "delay_minutes": DEFAULT_DELAY_MINUTES,
        "subject_dismiss_enabled": [],
        "kill_presentation_processes": DEFAULT_KILL_PRESENTATION_PROCESSES,
        "draw_animation_enabled": DEFAULT_DRAW_ANIMATION_ENABLED,
    }


def load_dismiss_config() -> dict:
    cfg = default_dismiss_config()
    if not os.path.exists(DISMISS_CONFIG_PATH):
        # 首次运行没有配置文件：自动写一份默认配置
        ensure_dismiss_config()
        return cfg
    try:
        with open(DISMISS_CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return cfg

    if "hotkey" in data:
        hk = str(data.get("hotkey", "")).strip()
        if hk:
            cfg["hotkey"] = hk

    # ---- 下课时间：新格式 dict ----
    raw_times = data.get("dismiss_times")
    if isinstance(raw_times, dict):
        groups = {}
        for k, v in raw_times.items():
            if not isinstance(v, dict):
                continue
            groups[str(k)] = {
                "label": str(v.get("label", "")),
                "days": _normalize_days(v.get("days", [])),
                "times": _normalize_times(v.get("times", [])),
            }
        if groups:
            cfg["dismiss_times"] = groups

    # ---- 旧格式：列表 -> 当作“每天都生效”放进 group_a ----
    elif isinstance(raw_times, list):
        old_times = _normalize_times(raw_times)
        if old_times:
            cfg["dismiss_times"] = {
                "group_a": {
                    "label": "每天（来自旧配置）",
                    "days": [0, 1, 2, 3, 4, 5, 6],
                    "times": old_times,
                },
                "group_b": {
                    "label": "周二 / 周四",
                    "days": [1, 3],
                    "times": [],
                },
            }

    # ---- 更旧格式：单个字符串 ----
    elif "dismiss_time" in data:
        old = str(data.get("dismiss_time", "")).strip()
        if old:
            cfg["dismiss_times"] = {
                "group_a": {
                    "label": "每天（来自旧配置）",
                    "days": [0, 1, 2, 3, 4, 5, 6],
                    "times": [old],
                },
                "group_b": {
                    "label": "周二 / 周四",
                    "days": [1, 3],
                    "times": [],
                },
            }

    # ---- 演示进程 ----
    procs = data.get("presentation_processes")
    if isinstance(procs, list):
        cleaned = [str(x).strip() for x in procs if str(x).strip()]
        if cleaned:
            cfg["presentation_processes"] = cleaned
    elif isinstance(procs, str) and procs.strip():
        parts = [p.strip() for p in procs.replace(";", ",").split(",") if p.strip()]
        if parts:
            cfg["presentation_processes"] = parts

    if "enabled" in data:
        cfg["enabled"] = _as_bool(data["enabled"], True)
    if "check_interval_seconds" in data:
        cfg["check_interval_seconds"] = data["check_interval_seconds"]
    if "silence_title" in data:
        cfg["silence_title"] = str(data["silence_title"])
    if "silence_hint" in data:
        cfg["silence_hint"] = str(data["silence_hint"])
    if "kill_presentation_processes" in data:
        cfg["kill_presentation_processes"] = _as_bool(
            data["kill_presentation_processes"],
            DEFAULT_KILL_PRESENTATION_PROCESSES,
        )
    if "draw_animation_enabled" in data:
        cfg["draw_animation_enabled"] = _as_bool(
            data["draw_animation_enabled"], DEFAULT_DRAW_ANIMATION_ENABLED,
        )

    # ---- 下课后的默认行为 window / bsod / wer ----
    if "behavior" in data:
        behavior = str(data.get("behavior", "")).strip().lower()
        if behavior in VALID_BEHAVIORS:
            cfg["behavior"] = behavior

    # ---- 下课后延迟分钟数 ----
    if "delay_minutes" in data:
        try:
            delay = int(data.get("delay_minutes", DEFAULT_DELAY_MINUTES))
        except (TypeError, ValueError):
            delay = DEFAULT_DELAY_MINUTES
        cfg["delay_minutes"] = max(0, min(MAX_DELAY_MINUTES, delay))

    # ---- 下课时启用防拖堂的学科 ----
    enabled_subjects = data.get("subject_dismiss_enabled")
    if isinstance(enabled_subjects, list):
        subjects = []
        for x in enabled_subjects:
            name = str(x).strip()
            if name and name not in subjects:
                subjects.append(name)
        cfg["subject_dismiss_enabled"] = subjects
    elif isinstance(enabled_subjects, str):
        subjects = [s.strip() for s in enabled_subjects.replace("，", ",").split(",")
                    if s.strip()]
        cfg["subject_dismiss_enabled"] = subjects
    return cfg


def save_dismiss_config(cfg: dict) -> bool:
    try:
        os.makedirs(os.path.dirname(DISMISS_CONFIG_PATH), exist_ok=True)
        with open(DISMISS_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def ensure_dismiss_config() -> bool:
    """确保 dismiss_config.json 存在；缺失时自动写入默认配置。"""
    if os.path.exists(DISMISS_CONFIG_PATH):
        return True
    return save_dismiss_config(default_dismiss_config())


def parse_time(text: str):
    """把 'HH:MM' 解析成 datetime.time，失败返回 None。"""
    try:
        h, m = str(text).strip().replace("：", ":").split(":")
        h, m = int(h.strip()), int(m.strip())
        if not (0 <= h <= 23 and 0 <= m <= 59):
            return None
        return dtime(h, m)
    except Exception:
        return None


# ---------- 按学科课程表 ----------
_PERIOD_SEPARATORS = ("-", "~", "－", "—")

# 星期：0=周一 … 6=周日；课程表里的 weekday 用英文缩写（也兼容全名 / 中文）
WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_WEEKDAY_ALIASES = {
    "mon": 0, "monday": 0, "周一": 0, "星期一": 0,
    "tue": 1, "tues": 1, "tuesday": 1, "周二": 1, "星期二": 1,
    "wed": 2, "wednesday": 2, "周三": 2, "星期三": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "周四": 3, "星期四": 3,
    "fri": 4, "friday": 4, "周五": 4, "星期五": 4,
    "sat": 5, "saturday": 5, "周六": 5, "星期六": 5,
    "sun": 6, "sunday": 6, "周日": 6, "周天": 6, "星期日": 6, "星期天": 6,
}


def parse_weekday(value):
    """把 'Mon' / 'monday' / '周一' / 0-6 解析成 0=周一…6=周日，失败返回 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= 6 else None
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.isdigit():
        d = int(raw)
        return d if 0 <= d <= 6 else None
    return _WEEKDAY_ALIASES.get(raw.lower())


_WEEKDAY_SEPARATORS = ("/", "、", ",", "，")


def parse_weekdays(value):
    """把单个 weekday、'Mon/Wed'、或数组解析成 [0..6]；有任一非法值返回 None。"""
    if isinstance(value, (list, tuple)):
        items = list(value)
    elif isinstance(value, str) and any(sep in value for sep in _WEEKDAY_SEPARATORS):
        raw = value
        for sep in _WEEKDAY_SEPARATORS:
            raw = raw.replace(sep, "/")
        items = [x for x in raw.split("/") if x.strip()]
    else:
        items = [value]
    if not items:
        return None
    result = []
    for item in items:
        wd = parse_weekday(item)
        if wd is None:
            return None
        if wd not in result:
            result.append(wd)
    return result


def parse_period(text):
    """把 'HH:MM-HH:MM' 解析成 (上课时间, 下课时间)，失败返回 None。

    下课时必须晚于上课时间（不支持跨零点的一节课）。
    """
    if not isinstance(text, str):
        return None
    raw = text.strip().replace(" ", "")
    for sep in _PERIOD_SEPARATORS:
        if sep in raw:
            left, right = raw.split(sep, 1)
            start = parse_time(left)
            end = parse_time(right)
            if start is None or end is None or end <= start:
                return None
            return start, end
    return None


def normalize_period(text):
    """把一节课的时间规范成 'HH:MM-HH:MM'，失败返回 None。"""
    parsed = parse_period(text)
    if parsed is None:
        return None
    start, end = parsed
    return (f"{start.hour:02d}:{start.minute:02d}"
            f"-{end.hour:02d}:{end.minute:02d}")


def _lesson_entries(raw):
    """把某学科的课程数据展开成 [(weekday原值, 时间原值, 是否旧格式), ...]。

    支持三种写法：
      - {"weekday": "Mon", "time": "08:00-08:40"}（单节课对象）
      - [{"weekday": "Mon", "time": "..."}, ...]（多节课数组，推荐）
      - ["08:00-08:40", ...]（旧格式：只有时间，按每天生效处理）
    无法识别时返回 None。
    """
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return None
    entries = []
    for item in raw:
        if isinstance(item, str):
            entries.append((None, item, True))
        elif isinstance(item, dict):
            weekday = item.get("weekday", item.get("day"))
            entries.append((weekday, item.get("time"), False))
        else:
            return None
    return entries


def normalize_subject_schedule(raw) -> dict:
    """宽松地把 JSON 数据规范化为 {学科: [{"weekday": ..., "time": ...}, ...]}。"""
    result = {}
    if not isinstance(raw, dict):
        return result
    for subject, raw_lessons in raw.items():
        name = str(subject).strip()
        if not name:
            continue
        entries = _lesson_entries(raw_lessons)
        if not entries:
            continue
        items = []
        for weekday_raw, time_raw, legacy in entries:
            norm = normalize_period(time_raw)
            if norm is None:
                continue
            if legacy:
                weekdays = list(WEEKDAY_NAMES)
            else:
                wds = parse_weekdays(weekday_raw)
                if wds is None:
                    continue
                weekdays = [WEEKDAY_NAMES[wd] for wd in wds]
            for wd_name in weekdays:
                item = {"weekday": wd_name, "time": norm}
                if item not in items:
                    items.append(item)
        if items:
            result[name] = items
    return result


def validate_subject_schedule(raw):
    """严格校验课程表数据，返回 (normalized, error)。

    normalized 为 {学科: [{"weekday": "Mon", "time": "HH:MM-HH:MM"}, ...]}；
    error 为 None 或错误说明。
    """
    if not isinstance(raw, dict):
        return None, (
            "课程表必须是 JSON 对象，例如 "
            '{"语文": [{"weekday": "Mon", "time": "08:00-08:40"}]}。'
        )
    normalized = {}
    for subject, raw_lessons in raw.items():
        name = str(subject).strip()
        if not name:
            return None, "学科名不能为空。"
        entries = _lesson_entries(raw_lessons)
        if entries is None:
            return None, (
                f"学科[{name}]的课程格式不正确：请使用 "
                '{"weekday": "Mon", "time": "08:00-08:40"} 或它的数组。'
            )
        if not entries:
            return None, f"学科[{name}]至少需要一节课的时间。"
        items = []
        for idx, (weekday_raw, time_raw, legacy) in enumerate(entries, 1):
            norm = normalize_period(time_raw)
            if norm is None:
                return None, (
                    f"学科[{name}]的第 {idx} 条课程时间格式不正确：{time_raw}"
                    "（请使用 HH:MM-HH:MM，且下课时间晚于上课时间）"
                )
            if legacy:
                weekdays = list(WEEKDAY_NAMES)
            else:
                wds = parse_weekdays(weekday_raw)
                if wds is None:
                    return None, (
                        f"学科[{name}]的第 {idx} 条课程 weekday 不正确："
                        f"{weekday_raw}（可用 Mon/Tue/Wed/Thu/Fri/Sat/Sun，"
                        "或周一…周日；多天可用 Mon/Wed 或数组）"
                    )
                weekdays = [WEEKDAY_NAMES[wd] for wd in wds]
            for wd_name in weekdays:
                item = {"weekday": wd_name, "time": norm}
                if item not in items:
                    items.append(item)
        normalized[name] = items
    return normalized, None


def load_subject_schedule_text() -> str:
    """读取 subject_schedule.json 的原始文本；不存在或读取失败时返回空串。"""
    if not os.path.exists(SUBJECT_SCHEDULE_PATH):
        return ""
    try:
        # utf-8-sig：兼容记事本保存的带 BOM 的 UTF-8 文件
        with open(SUBJECT_SCHEDULE_PATH, encoding="utf-8-sig") as f:
            return f.read()
    except Exception as e:
        logger.error("读取课程表失败：%s", e)
        return ""


def load_subject_schedule() -> dict:
    """读取 subject_schedule.json；不存在或格式错误时返回空课程表。"""
    text = load_subject_schedule_text()
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except Exception as e:
        logger.error("解析课程表失败：%s", e)
        return {}
    return normalize_subject_schedule(data)


def save_subject_schedule(schedule: dict) -> bool:
    try:
        os.makedirs(os.path.dirname(SUBJECT_SCHEDULE_PATH), exist_ok=True)
        with open(SUBJECT_SCHEDULE_PATH, "w", encoding="utf-8") as f:
            json.dump(normalize_subject_schedule(schedule), f,
                      ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        logger.error("保存课程表失败：%s", e)
        return False


# ---------- Windows 进程查询/结束 ----------
def get_running_exe_names() -> set:
    if os.name != "nt":
        return set()
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        output = subprocess.check_output(
            ["tasklist", "/NH", "/FO", "CSV"],
            creationflags=creationflags,
            stderr=subprocess.DEVNULL,
        ).decode("mbcs", errors="ignore")
    except Exception:
        return set()

    names = set()
    for line in output.splitlines():
        line = line.strip()
        if not line or not line.startswith('"'):
            continue
        end = line.find('"', 1)
        if end > 1:
            names.add(line[1:end].lower())
    return names


def is_any_process_running(processes) -> bool:
    if not processes:
        return False
    running = get_running_exe_names()
    if not running:
        return False
    for p in processes:
        if str(p).strip().lower() in running:
            return True
    return False


def kill_one_process(exe_name: str) -> bool:
    if os.name != "nt":
        return False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["taskkill", "/F", "/IM", exe_name],
            creationflags=creationflags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return True
    except Exception:
        return False


def kill_processes(processes) -> bool:
    ok = False
    for p in processes or []:
        name = str(p).strip()
        if not name:
            continue
        if kill_one_process(name):
            ok = True
    return ok


# ---------- “保持安静”全屏窗口 ----------
class SilenceWindow(QWidget):
    def __init__(self, title="保持安静", hint="", on_close=None):
        super().__init__(None)
        self._on_close = on_close
        self._closed = False
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet("background-color: #0b1a2b;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(60, 60, 60, 60)
        layout.setSpacing(32)

        title_label = QLabel(title)
        title_label.setAlignment(Qt.AlignCenter)
        title_label.setStyleSheet(
            "color: #ffcc00; font-size: 72px; font-weight: bold;"
        )

        hint_label = QLabel(hint or "上课已结束，请保持安静\n按 Esc 或 Ctrl+W 关闭本窗口")
        hint_label.setAlignment(Qt.AlignCenter)
        hint_label.setStyleSheet("color: #e0e6ef; font-size: 26px;")

        bubble_label = QLabel("呼…安静休息一下吧～")
        bubble_label.setAlignment(Qt.AlignCenter)
        bubble_label.setStyleSheet("color: #9fd0ff; font-size: 22px;")

        # 大肥鱼：播完“打哈欠 → 蜷起来睡觉”的动作后定格，陪大家安静休息
        fish_size = 340
        try:
            screen_h = QApplication.primaryScreen().availableGeometry().height()
            fish_size = max(220, min(340, int(screen_h * 0.42)))
        except Exception:
            pass
        self._fish = ActionFish("sleep", size=fish_size, parent=self)

        layout.addStretch(1)
        layout.addWidget(title_label)
        layout.addWidget(hint_label)
        layout.addSpacing(18)
        layout.addWidget(bubble_label)
        layout.addWidget(self._fish, 0, Qt.AlignHCenter)
        layout.addStretch(1)

        sc1 = QShortcut(QKeySequence("Esc"), self)
        sc1.activated.connect(self.close)
        sc2 = QShortcut(QKeySequence("Ctrl+W"), self)
        sc2.activated.connect(self.close)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        if event.modifiers() & Qt.ControlModifier and event.key() == Qt.Key_W:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        try:
            self._fish.stop()
        except Exception:
            pass
        if self._closed:
            return
        self._closed = True
        if self._on_close:
            try:
                self._on_close()
            except Exception:
                pass
        super().closeEvent(event)


# ---------- 模拟 Windows 蓝屏 ----------
def _screen_size() -> tuple:
    """返回主屏尺寸（像素）；获取失败时按 1920×1080 处理。"""
    try:
        geo = QApplication.primaryScreen().geometry()
        if geo.width() > 0 and geo.height() > 0:
            return geo.width(), geo.height()
    except Exception:
        pass
    return 1920, 1080


def _clamp(low: float, value: float, high: float) -> int:
    """对应 CSS 的 clamp(low, value, high)，返回整数像素。"""
    return int(max(low, min(high, value)))


class _FakeQRCode(QWidget):
    """仿 bsod.html 里用 canvas 画的“看起来像”二维码的白色方块。

    25×25 随机模块 + 四周 2 格静区 + 三个角的定位方块；每次创建都重新随机，
    和网页版一样只是个装饰。
    """

    MODULES = 25
    QUIET = 2

    def __init__(self, size: int = 100, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._grid = self._build_grid()

    @classmethod
    def _build_grid(cls):
        n = cls.MODULES
        grid = [[random.random() < 0.46 for _ in range(n)] for _ in range(n)]

        def finder(ox: int, oy: int) -> None:
            for y in range(-1, 8):
                for x in range(-1, 8):
                    gx, gy = ox + x, oy + y
                    if not (0 <= gx < n and 0 <= gy < n):
                        continue
                    if 0 <= x <= 6 and 0 <= y <= 6:
                        ring = x in (0, 6) or y in (0, 6)
                        core = 2 <= x <= 4 and 2 <= y <= 4
                        grid[gy][gx] = ring or core
                    else:
                        grid[gy][gx] = False   # 定位块周围的留白

        finder(0, 0)
        finder(n - 7, 0)
        finder(0, n - 7)
        return grid

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.fillRect(self.rect(), QColor("#ffffff"))

        count = self.MODULES + self.QUIET * 2
        mod = self.width() / float(count)
        offset = self.QUIET * mod
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#000000"))
        for y, row in enumerate(self._grid):
            for x, filled in enumerate(row):
                if filled:
                    painter.drawRect(QRectF(offset + x * mod,
                                            offset + y * mod, mod, mod))


class BsodWindow(QWidget):
    """模拟 Windows 蓝屏（BSOD）全屏界面：

    - 纯蓝底 #0078d7、白色细体字，内容左对齐、整体居中，宽度上限 860；
    - 大号哭脸 + 提示语 + “xx% 完成” + 假二维码 + 停止代码；
    - 进入时淡入；“xx% 完成”随机步进（偶尔卡顿），到 100% 后停留 2 秒
      自动关闭（另有总时长兜底）；
    - 按 Esc / Ctrl+W 可提前退出模拟；
    - 关闭后通过 on_close 回调结束目标演示进程。
    """

    AUTO_CLOSE_SECONDS = 75   # 总时长兜底，避免窗口永远关不掉

    def __init__(self, on_close=None):
        super().__init__(None)
        self._on_close = on_close
        self._closed = False
        self._percent_value = 0
        self._fade_started = False

        self.setObjectName("bsodWindow")
        self.setWindowTitle("Windows")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet("#bsodWindow { background-color: #0078d7; }")

        self._build_ui()
        self._build_timers()

    # ---------- 界面 ----------
    def _label(self, text: str, px: int, weight=QFont.Normal,
               color: str = "#ffffff", family: str = "Microsoft YaHei UI",
               wrap: bool = False) -> QLabel:
        label = QLabel(text, self._content)
        font = QFont(family)
        font.setPixelSize(px)
        font.setWeight(weight)
        label.setFont(font)
        label.setStyleSheet(
            f"background-color: transparent; color: {color};"
        )
        label.setWordWrap(wrap)
        return label

    def _build_ui(self):
        vw, vh = _screen_size()

        # 字号 / 间距按 bsod.html 的 clamp() 规则换算（对应 vw / vh）
        sad_px = _clamp(64, vw * 0.11, 128)
        msg_px = _clamp(16, vw * 0.019, 24)
        detail_px = _clamp(12, vw * 0.0115, 14)

        # HTML 的 padding: 5vh 8vw（宽度很夸张时给左右边距设个上限）
        h_margin = min(max(40, int(vw * 0.08)), 200)
        v_margin = max(32, int(vh * 0.05))
        gap_sad = _clamp(24, vh * 0.04, 48)
        gap_msg = _clamp(20, vh * 0.035, 40)
        gap_pct = _clamp(24, vh * 0.05, 56)
        gap_detail = _clamp(16, vw * 0.025, 28)
        qr_px = 84 if vw <= 520 else 100

        self._content = QWidget(self)
        # .screen 的 max-width：先按屏幕宽度定，全屏后 resizeEvent 再校正
        self._content.setFixedWidth(min(860, vw))
        self._content.setStyleSheet("background-color: transparent;")

        col = QVBoxLayout(self._content)
        col.setContentsMargins(h_margin, v_margin, h_margin, v_margin)
        col.setSpacing(0)

        col.addWidget(self._label(":(", sad_px, QFont.ExtraLight, family="Segoe UI"))
        col.addSpacing(gap_sad)

        col.addWidget(self._label(
            "你的电脑遇到问题，需要重新启动。"
            "我们只收集某些错误信息，然后为你重新启动。",
            msg_px, QFont.Light, wrap=True,
        ))
        col.addSpacing(gap_msg)

        # 百分比单独一行，数值随计时器刷新
        self._percent_label = self._label("0% 完成", msg_px, QFont.Light)
        col.addWidget(self._percent_label)
        col.addSpacing(gap_pct)

        details = QHBoxLayout()
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(gap_detail)

        self._qr = _FakeQRCode(qr_px, self._content)
        details.addWidget(self._qr, 0, Qt.AlignTop)

        info_box = QVBoxLayout()
        info_box.setContentsMargins(0, 0, 0, 0)
        info_box.setSpacing(max(4, int(detail_px * 0.7)))
        info_box.addWidget(self._label(
            "有关此问题的详细信息和可能的解决方法，请访问 "
            "https://www.windows.com/stopcode",
            detail_px, QFont.Light, "#ebf4fc", wrap=True,
        ))
        info_box.addWidget(self._label(
            "如果致电支持人员，请向他们提供以下信息：\n"
            "停止代码：CRITICAL_PROCESS_DIED",
            detail_px, QFont.Light, "#ebf4fc", wrap=True,
        ))
        details.addLayout(info_box, 1)
        col.addLayout(details)

        # 内容整体水平、垂直居中（文字左对齐）
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addStretch(1)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addStretch(1)
        row.addWidget(self._content)
        row.addStretch(1)
        root.addLayout(row)

        root.addStretch(1)

    def _build_timers(self):
        # 淡入（对应 bsod.html 的 fadeIn 动画）
        self._effect = QGraphicsOpacityEffect(self._content)
        self._effect.setOpacity(0.0)
        self._content.setGraphicsEffect(self._effect)

        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(600)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.OutCubic)

        self._percent_timer = QTimer(self)
        self._percent_timer.setSingleShot(True)
        self._percent_timer.timeout.connect(self._advance_percent)

        self._auto_close_timer = QTimer(self)
        self._auto_close_timer.setSingleShot(True)
        self._auto_close_timer.timeout.connect(self.close)
        self._auto_close_timer.start(self.AUTO_CLOSE_SECONDS * 1000)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._fade_started:
            self._fade_started = True
            self._fade.start()
            self._schedule_percent()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 固定内容列宽度（≤860），避免 QLabel 的 sizeHint 把整列挤窄，
        # 保证和网页版一样是“860 宽的内容块 + 8vw 内边距”。
        target = min(860, self.width())
        if self._content.width() != target:
            self._content.setFixedWidth(target)

    # ---------- 进度 ----------
    def _schedule_percent(self):
        # 像真的一样忽快忽慢，偶尔停一下
        interval = random.randint(350, 900)
        if random.random() < 0.07:
            interval += random.randint(600, 1200)
        self._percent_timer.start(interval)

    def _advance_percent(self):
        if self._percent_value >= 100 or self._closed:
            return
        self._percent_value = min(100, self._percent_value + random.randint(1, 3))
        self._percent_label.setText(f"{self._percent_value}% 完成")
        if self._percent_value >= 100:
            # 100% 后停留 2 秒再自动关闭（网页版是循环，这里要收场）
            QTimer.singleShot(2000, self.close)
            return
        self._schedule_percent()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        if event.modifiers() & Qt.ControlModifier and event.key() == Qt.Key_W:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        try:
            self._percent_timer.stop()
            self._auto_close_timer.stop()
            self._fade.stop()
        except Exception:
            pass
        if not self._closed:
            self._closed = True
            if self._on_close:
                try:
                    self._on_close()
                except Exception:
                    pass
        super().closeEvent(event)


# ---------- 模拟进程异常（Windows 错误报告） ----------
class WerWindow(QWidget):
    """模拟 Windows“正在向 Microsoft 报告问题”对话框。

    调用方（DismissGuard）会在弹出本窗口的同时结束目标演示进程，这里只负责
    显示一个足够像 Windows 错误报告（WER）的界面，并在若干秒后自动关闭。
    """

    AUTO_CLOSE_SECONDS = 12

    def __init__(self, process_name: str = "", on_close=None):
        super().__init__(None)
        self._on_close = on_close
        self._closed = False

        self.setWindowTitle("Windows 正在向 Microsoft 报告问题")
        self.setWindowFlags(
            Qt.Window | Qt.WindowStaysOnTopHint
            | Qt.CustomizeWindowHint | Qt.WindowTitleHint
            | Qt.WindowCloseButtonHint
        )
        self.setFixedSize(520, 320)
        self.setStyleSheet(
            "QWidget { background-color: #f0f0f0; }"
            "QLabel { background: transparent; color: #1f1f1f;"
            " font-family: 'Microsoft YaHei UI'; }"
            "QPushButton { background-color: #e1e1e1; border: 1px solid #adadad;"
            " padding: 5px 18px; min-width: 96px; font-size: 13px; }"
            "QPushButton:hover { background-color: #e5f1fb; border-color: #0078d7; }"
            "QProgressBar { border: 1px solid #9d9d9d; background: #ffffff;"
            " height: 16px; }"
            "QProgressBar::chunk { background-color: #06b025; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 18)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(14)

        icon = QLabel("✕")
        icon.setFixedSize(44, 44)
        icon.setAlignment(Qt.AlignCenter)
        icon.setStyleSheet(
            "background-color: #d9534f; color: #ffffff; border-radius: 22px;"
            " font-size: 26px; font-weight: bold;"
        )
        header.addWidget(icon)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel(
            f"{process_name or '演示程序'} 已停止工作"
        )
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        subtitle = QLabel("Windows 正在向 Microsoft 报告问题")
        subtitle.setStyleSheet("font-size: 14px; color: #333333;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)
        layout.addLayout(header)

        detail = QLabel(
            "Windows 正在向 Microsoft 报告问题。\n"
            "如果找到解决方案，Windows 将在下次登录时通知你。\n\n"
            "正在检查该问题的解决方案…"
        )
        detail.setWordWrap(True)
        detail.setStyleSheet("font-size: 13px; color: #333333;")
        layout.addWidget(detail)

        self._progress = QProgressBar(self)
        self._progress.setRange(0, 0)   # 不确定进度：WER 的滚动条效果
        self._progress.setTextVisible(False)
        layout.addWidget(self._progress)

        layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_btn = QPushButton("关闭程序", self)
        close_btn.clicked.connect(self.close)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        self._auto_close_timer = QTimer(self)
        self._auto_close_timer.setSingleShot(True)
        self._auto_close_timer.timeout.connect(self.close)
        self._auto_close_timer.start(self.AUTO_CLOSE_SECONDS * 1000)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        try:
            self._auto_close_timer.stop()
        except Exception:
            pass
        if not self._closed:
            self._closed = True
            if self._on_close:
                try:
                    self._on_close()
                except Exception:
                    pass
        super().closeEvent(event)


# ---------- 后台守卫 ----------
class DismissGuard(QObject):
    """按星期分组的下课时间守卫。

    每个 (日期, 时间点) 独立触发一次；跨天自动清空已处理记录。
    触发时只根据“今天星期几”所归属分组的时间列表判断。

    触发流程：
      1. 到达下课时间且演示进程仍在运行 -> 把任务挂起（_pending）；
      2. 若配置了延迟分钟数，则等待 N 分钟再执行；否则下一个事件循环执行；
      3. 延迟期间（防拖堂窗口尚未激活）按 Ctrl+Shift+C 可取消挂起任务；
      4. 执行时按 behavior 弹出“保持安静”页 / 蓝屏 / WER 对话框。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = load_dismiss_config()
        self._subject_schedule = load_subject_schedule()
        self._handled = set()          # "YYYY-MM-DD HH:MM"
        self._last_date = None
        self._active_window = None     # 当前正在显示的防拖堂窗口
        self._active_behavior = None   # 当前窗口对应的行为
        self._pending_processes = []
        self._pending = None           # 已到时间、等待延迟结束后执行的任务
        self._pending_timer = None     # 延迟倒计时（单次）

        self._timer = QTimer(self)
        self._timer.setInterval(self._interval_ms())
        self._timer.timeout.connect(self._tick)
        self._hotkey_listener = None

    # ---------- 配置 ----------
    def _interval_ms(self) -> int:
        try:
            sec = int(self.cfg.get("check_interval_seconds", 3))
        except (TypeError, ValueError):
            sec = 3
        return max(1, sec) * 1000

    def _behavior(self) -> str:
        value = self.cfg.get("behavior", DEFAULT_BEHAVIOR)
        if isinstance(value, str) and value.strip().lower() in VALID_BEHAVIORS:
            return value.strip().lower()
        return DEFAULT_BEHAVIOR

    def _delay_seconds(self) -> int:
        try:
            minutes = int(self.cfg.get("delay_minutes", DEFAULT_DELAY_MINUTES))
        except (TypeError, ValueError):
            minutes = DEFAULT_DELAY_MINUTES
        return max(0, min(MAX_DELAY_MINUTES, minutes)) * 60

    def _groups(self) -> dict:
        groups = self.cfg.get("dismiss_times")
        if isinstance(groups, dict):
            return groups
        return {}

    def _times_for_weekday(self, weekday: int) -> list:
        """返回指定星期几（0=周一…6=周日）对应的下课时间列表。"""
        for group in self._groups().values():
            if not isinstance(group, dict):
                continue
            if weekday in group.get("days", []):
                return [str(t).strip() for t in group.get("times", []) if str(t).strip()]
        return []

    def _presentation_processes(self) -> list:
        raw = self.cfg.get("presentation_processes")
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        return list(DEFAULT_PRESENTATION_PROCESSES)

    def _kill_on_dismiss(self) -> bool:
        """防拖堂界面关闭后是否结束演示进程（WER 在弹出时结束）。"""
        return _as_bool(
            self.cfg.get("kill_presentation_processes"),
            DEFAULT_KILL_PRESENTATION_PROCESSES,
        )

    def _enabled_subjects(self) -> list:
        """返回在下课时启用防拖堂的学科列表。"""
        raw = self.cfg.get("subject_dismiss_enabled")
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        return []

    def _subject_mode_enabled(self) -> bool:
        """是否启用了“按学科防拖堂”（至少勾选了一个学科）。

        只要勾选过学科，就只按课程表触发，不再使用按星期分组的下课时间；
        即使课程表缺失或读不到，也不会退回按星期模式，避免在非选中学科的
        下课时间误弹窗。
        """
        return bool(self._enabled_subjects())

    def _subject_dismiss_times(self, weekday: int) -> dict:
        """返回指定星期几、且学科启用了防拖堂的 {下课时间(HH:MM): 学科}。

        同一时间有多个学科下课时，取启用列表中靠前的那个（触发只按时间做一次）。
        """
        result = {}
        schedule = self._subject_schedule or {}
        for subject in self._enabled_subjects():
            lessons = schedule.get(subject)
            if not isinstance(lessons, list):
                continue
            for lesson in lessons:
                if not isinstance(lesson, dict):
                    continue
                weekdays = parse_weekdays(lesson.get("weekday"))
                if not weekdays or weekday not in weekdays:
                    continue
                parsed = parse_period(lesson.get("time"))
                if parsed is None:
                    continue
                end = parsed[1]
                end_str = f"{end.hour:02d}:{end.minute:02d}"
                result.setdefault(end_str, subject)
        return result

    def _dismiss_entries_for_today(self, weekday: int) -> list:
        """返回当天的下课时间 [(HH:MM, 学科或 None)]。

        勾选了按学科防拖堂后，只使用课程表中选中学科的时间（按星期的时间
        整组忽略）；否则只使用按星期分组的时间。
        """
        entries = []
        seen = set()

        if self._subject_mode_enabled():
            for end_str, subject in self._subject_dismiss_times(weekday).items():
                if end_str in seen:
                    continue
                seen.add(end_str)
                entries.append((end_str, subject))
            return entries

        for t_str in self._times_for_weekday(weekday):
            t = parse_time(t_str)
            if t is None:
                continue
            canon = f"{t.hour:02d}:{t.minute:02d}"
            if canon in seen:
                continue
            seen.add(canon)
            entries.append((canon, None))

        return entries

    # ---------- 生命周期 ----------
    def start(self):
        self.cfg = load_dismiss_config()
        self._subject_schedule = load_subject_schedule()
        self._timer.setInterval(self._interval_ms())
        self._init_handled_on_start()
        self._timer.start()
        self._start_hotkey_listener()

    def stop(self):
        self._timer.stop()
        self._cancel_pending("程序退出")
        self._stop_hotkey_listener()

    def reload_config(self):
        self.cfg = load_dismiss_config()
        self._subject_schedule = load_subject_schedule()
        self._timer.setInterval(self._interval_ms())
        self._cancel_pending("配置已更新")   # 延迟任务按新配置重新计时
        # 保留当天已经触发过的时间点，避免改设置后同一节课重复弹窗
        old_handled = set(self._handled)
        today = datetime.now().date().isoformat()
        self._init_handled_on_start()
        self._handled |= {k for k in old_handled if k.startswith(today)}
        self._start_hotkey_listener()      # 快捷键可能被改，重启监听

    def close_silence_window(self):
        """关闭当前正在显示的防拖堂窗口（保持安静 / 蓝屏 / WER）。"""
        if self._active_window is not None:
            try:
                self._active_window.close()
            except Exception:
                pass
            self._active_window = None
            self._active_behavior = None

    # ---------- 全局快捷键 ----------
    def _hotkey_string(self) -> str:
        cfg = self.cfg or {}
        hk = cfg.get("hotkey")
        if isinstance(hk, str) and hk.strip():
            return hk.strip()
        return DEFAULT_HOTKEY

    def _start_hotkey_listener(self):
        """(重新)启动全局快捷键监听（弹窗键 + 取消键 Ctrl+Shift+C）。"""
        self._stop_hotkey_listener()
        listener = HotkeyListener(
            self._hotkey_string(), cancel_hotkey=CANCEL_HOTKEY, parent=self,
        )
        listener.triggered.connect(self._on_hotkey_triggered)
        listener.cancel_triggered.connect(self._on_cancel_hotkey)
        listener.error_occurred.connect(
            lambda msg: logger.error("全局快捷键监听失败：%s", msg)
        )
        listener.start()
        self._hotkey_listener = listener

    def _stop_hotkey_listener(self):
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
            self._hotkey_listener = None

    def _on_hotkey_triggered(self):
        """主线程槽函数：快捷键触发时立即弹出防拖堂窗口。

        行为约定（与自动触发保持一致）：
          - 不受 cfg["enabled"] 影响（用户显式按键就是要弹）；
          - 先取消挂起的延迟任务，避免重复弹窗；
          - 按当前配置的 behavior 弹出对应界面；
          - 关闭窗口后仍会按配置结束演示进程（WER 在弹出时已结束）。
        """
        self._cancel_pending("手动触发")
        self._pending_processes = self._presentation_processes()
        self._start_behavior(self._behavior())

    def _on_cancel_hotkey(self):
        """主线程槽函数：Ctrl+Shift+C 取消尚未弹出的防拖堂任务。"""
        if self._cancel_pending("按下 Ctrl+Shift+C"):
            self._notify("已取消防拖堂弹窗")

    # ---------- 内部 ----------
    def _cancel_pending(self, reason: str = "") -> bool:
        """取消挂起的延迟任务；返回是否有任务被取消。"""
        if self._pending is None and not (
            self._pending_timer is not None and self._pending_timer.isActive()
        ):
            return False
        if self._pending_timer is not None:
            self._pending_timer.stop()
        self._pending = None
        if reason:
            logger.info("已取消待执行的防拖堂任务（%s）", reason)
        return True

    def _notify(self, text: str):
        """尽量用桌宠气泡提示一下，失败则忽略。"""
        parent = self.parent()
        say = getattr(parent, "_pet_say", None)
        if callable(say):
            try:
                say(text, 4)
                return
            except Exception:
                pass
        logger.info("%s", text)

    def _pending_timer_start(self, seconds: int):
        if self._pending_timer is None:
            self._pending_timer = QTimer(self)
            self._pending_timer.setSingleShot(True)
            self._pending_timer.timeout.connect(self._fire_pending)
        self._pending_timer.start(max(0, int(seconds)) * 1000)

    def _init_handled_on_start(self):
        """取当天全部下课时间（按星期 + 按学科）；把已过去较久的标记为已处理。"""
        now = datetime.now()
        today = now.date().isoformat()
        self._last_date = today
        self._handled = set()
        # 延迟弹窗时，“刚下课但还在等待延迟”的时间点也不应被当成已过期
        grace = STARTUP_GRACE_SECONDS + self._delay_seconds()
        for t_str, _subject in self._dismiss_entries_for_today(now.weekday()):
            t = parse_time(t_str)
            if t is None:
                continue
            target_dt = datetime.combine(now.date(), t)
            if (now - target_dt).total_seconds() > grace:
                self._handled.add(f"{today} {t_str}")

    def _tick(self):
        if not self.cfg.get("enabled", True):
            return

        now = datetime.now()
        today = now.date().isoformat()
        weekday = now.weekday()  # 0=周一 … 6=周日

        if self._last_date != today:
            self._last_date = today
            self._handled = {k for k in self._handled if k.startswith(today)}

        entries = self._dismiss_entries_for_today(weekday)
        if not entries:
            return

        processes = self._presentation_processes()

        for t_str, subject in entries:
            t = parse_time(t_str)
            if t is None:
                continue
            key = f"{today} {t_str}"
            if key in self._handled:
                continue
            if now.time() < t:
                continue

            self._handled.add(key)

            if self._active_window is not None:
                continue
            if self._pending is not None:
                # 已有一个等待延迟执行的任务，不重复排队
                continue

            if is_any_process_running(processes):
                self._pending = {
                    "key": key,
                    "processes": list(processes),
                    "subject": subject,
                }
                delay = self._delay_seconds()
                if delay > 0:
                    label = f"[{subject}] " if subject else ""
                    logger.info(
                        "%s%s 已下课，%d 分钟后显示防拖堂页面"
                        "（Ctrl+Shift+C 可取消）",
                        label, t_str, delay // 60,
                    )
                self._pending_timer_start(delay)
                break

    def _fire_pending(self):
        """延迟结束（或延迟为 0 时的下一轮事件循环）执行挂起的防拖堂任务。"""
        pending = self._pending
        self._pending = None
        if pending is None:
            return
        if self._active_window is not None:
            return

        procs = list(pending.get("processes") or self._presentation_processes())
        subject = pending.get("subject")

        # 延迟期间演示进程可能已经退出：此时说明没有拖堂，不再弹窗
        if procs and not is_any_process_running(procs):
            label = f"[{subject}] " if subject else ""
            logger.info("延迟结束时%s演示进程已退出，取消本次弹窗", label)
            return

        self._pending_processes = procs
        self._start_behavior(self._behavior())

    def _start_behavior(self, behavior: str):
        """按 behavior 打开对应的防拖堂界面。"""
        if behavior == BEHAVIOR_BSOD:
            self._show_bsod()
        elif behavior == BEHAVIOR_WER:
            self._show_wer()
        else:
            self._show_silence()

    def _focus_existing(self) -> bool:
        """已有窗口时置顶并返回 True。"""
        if self._active_window is None:
            return False
        try:
            self._active_window.raise_()
            self._active_window.activateWindow()
        except Exception:
            pass
        return True

    def _show_silence(self):
        if self._focus_existing():
            return

        title = str(self.cfg.get("silence_title") or "保持安静")
        hint = str(self.cfg.get("silence_hint") or "")
        self._active_window = SilenceWindow(
            title=title, hint=hint, on_close=self._on_behavior_closed,
        )
        self._active_behavior = BEHAVIOR_WINDOW
        self._active_window.showFullScreen()
        self._active_window.raise_()
        self._active_window.activateWindow()
        self._active_window.setFocus()

    def _show_bsod(self):
        if self._focus_existing():
            return
        self._active_window = BsodWindow(on_close=self._on_behavior_closed)
        self._active_behavior = BEHAVIOR_BSOD
        self._active_window.showFullScreen()
        self._active_window.raise_()
        self._active_window.activateWindow()
        self._active_window.setFocus()

    def _show_wer(self):
        if self._focus_existing():
            return

        procs = self._pending_processes or self._presentation_processes()
        process_name = procs[0] if procs else "演示程序"

        # 模拟进程异常：按设置结束目标进程，再显示“正在向 Microsoft 报告问题”
        if self._kill_on_dismiss():
            killed = kill_processes(procs)
            logger.info("模拟进程异常：已结束 %s（成功=%s）", procs, killed)
        else:
            logger.info("已关闭“结束演示进程”，WER 弹出时跳过结束进程")
        self._pending_processes = []

        self._active_window = WerWindow(
            process_name=process_name, on_close=self._on_behavior_closed,
        )
        self._active_behavior = BEHAVIOR_WER
        self._active_window.show()
        self._active_window.raise_()
        self._active_window.activateWindow()
        # 居中显示
        try:
            screen = QApplication.primaryScreen().availableGeometry()
            self._active_window.move(
                screen.center().x() - self._active_window.width() // 2,
                screen.center().y() - self._active_window.height() // 2,
            )
        except Exception:
            pass

    def _on_behavior_closed(self):
        behavior = self._active_behavior
        self._active_window = None
        self._active_behavior = None

        if behavior == BEHAVIOR_WER:
            # WER 在弹出时已结束进程，这里不再重复
            self._pending_processes = []
            return

        procs = self._pending_processes or self._presentation_processes()
        self._pending_processes = []
        if self._kill_on_dismiss():
            kill_processes(procs)
        else:
            logger.info("已关闭“结束演示进程”，关闭界面后跳过结束进程")
