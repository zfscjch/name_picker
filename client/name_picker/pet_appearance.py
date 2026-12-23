# -*- coding: utf-8 -*-
"""桌宠外观与动作配置：读取 client/pet_actions.json，并记住当前选择的外观。

文件结构（字段都可省略）：

```
{
  "default": "deepseek",
  "appearances": [
    {
      "id": "deepseek",
      "name": "DeepSeek Chan",
      "pet_action": "pet_actions.png",     # 运行时动作表（相对 client/）
      "source": "pics/All.webp",           # 原始素材（仅作记录 / 生成用）
      "static": "pet.png",                 # 动作表缺失时的静态兜底图
      "walk": {
        "row": 6,                          # 朝左的行走行（与动作共用同一张 pet_action 动作表）
        "right_row": 1,                    # 朝右的行走行；省略时水平镜像 row
        "frames": 8, "frame_ms": 150,      # 取该行前多少格、每帧毫秒
        "bob_px": 4, "bob_count": 2        # 可选的步态上下起伏
      },
      "actions": [
        {
          "id": "drum",
          "name": "敲鼓",
          "menu_label": "🥁  敲一段",       # 有 menu_label 才会出现在右键菜单里
          "row": 4, "frames": 6, "interval_ms": 120,
          "loop": true, "duration_ms": 3500,
          "block_walk": true,
          "say": ["咚咚咚！给你来一段～"],
          "say_seconds": 2.6
        }
      ]
    }
  ]
}
```

动作字段说明：
- ``row`` / ``frames`` / ``interval_ms``：动作表里这一动作占哪一行、前多少格、每帧毫秒数。
- 行走帧同样从 ``pet_action`` 指向的动作表里按行切出，不再使用独立的 SVG / PNG 行走素材。
- ``menu_label`` / ``menu_active_label``：右键菜单里的文字；开关型动作用 ``toggle: true``。
- ``block_walk``：动作播放期间不走路；``pause_walk``：动作播放期间忽略散步时间表。
- ``say`` / ``say_seconds``：触发时随机说一句；``stop_say`` 用于关闭开关型动作。
- ``hearts`` / ``jump`` / ``walk_boost_seconds``：爱心数量、起跳高度、加速秒数。

当前外观保存在 ``pet_config.json`` 的 ``appearance`` 字段；为空时使用 ``default``。
"""
import json
import logging

from .config import ui_path
from .pet_config import load_pet_config, save_pet_config

logger = logging.getLogger(__name__)

APPEARANCES_PATH = ui_path("pet_actions.json")


def _as_int(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _as_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off", ""):
            return False
    return default


def _as_lines(value):
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    lines = []
    for item in value:
        text = str(item).strip()
        if text:
            lines.append(text)
    return lines


def _normalize_action(raw) -> dict:
    if not isinstance(raw, dict):
        return None
    action_id = str(raw.get("id") or "").strip()
    if not action_id:
        return None

    row = None
    row_raw = raw.get("row")
    if row_raw is not None and str(row_raw).strip() != "":
        row = _as_int(row_raw, None)
    frames = max(0, _as_int(raw.get("frames"), 0))
    if row is None or frames <= 0:
        row = None
        frames = 0

    return {
        "id": action_id,
        "name": str(raw.get("name") or action_id),
        "menu_label": str(raw.get("menu_label") or "").strip(),
        "menu_active_label": str(raw.get("menu_active_label") or "").strip(),
        "row": row,
        "frames": frames,
        "interval_ms": max(10, _as_int(raw.get("interval_ms"), 150)),
        "loop": _as_bool(raw.get("loop"), False),
        "duration_ms": max(0, _as_int(raw.get("duration_ms"), 0)),
        "hold_last": _as_bool(raw.get("hold_last"), False),
        "toggle": _as_bool(raw.get("toggle"), False),
        "block_walk": _as_bool(raw.get("block_walk"), False),
        "pause_walk": _as_bool(raw.get("pause_walk"), False),
        "say": _as_lines(raw.get("say")),
        "say_seconds": max(0.5, _as_float(raw.get("say_seconds"), 3.0)),
        "stop_say": _as_lines(raw.get("stop_say")),
        "stop_say_seconds": max(0.5, _as_float(raw.get("stop_say_seconds"), 2.5)),
        "hearts": max(0, _as_int(raw.get("hearts"), 0)),
        "jump": max(0.0, _as_float(raw.get("jump"), 0.0)),
        "walk_boost_seconds": max(0.0, _as_float(raw.get("walk_boost_seconds"), 0.0)),
    }


def _normalize_walk(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    row = None
    row_raw = raw.get("row")
    if row_raw is not None and str(row_raw).strip() != "":
        row = _as_int(row_raw, None)
        if row is not None and row < 0:
            row = None
    right_row = None
    right_raw = raw.get("right_row")
    if right_raw is not None and str(right_raw).strip() != "":
        right_row = _as_int(right_raw, None)
        if right_row is not None and right_row < 0:
            right_row = None
    frames = max(0, _as_int(raw.get("frames"), 0))
    if row is None or frames <= 0:
        row = None
        right_row = None
        frames = 0
    return {
        "row": row,
        "right_row": right_row,
        "frames": frames,
        "frame_ms": max(5.0, _as_float(raw.get("frame_ms"), 150.0)),
        "bob_px": max(0.0, _as_float(raw.get("bob_px"), 4.0)),
        "bob_count": max(0.0, _as_float(raw.get("bob_count"), 2.0)),
    }


def _normalize_appearance(raw) -> dict:
    if not isinstance(raw, dict):
        return None
    appearance_id = str(raw.get("id") or "").strip()
    if not appearance_id:
        return None
    actions = []
    for item in raw.get("actions") or []:
        action = _normalize_action(item)
        if action is not None:
            actions.append(action)
    return {
        "id": appearance_id,
        "name": str(raw.get("name") or appearance_id),
        "pet_action": str(raw.get("pet_action") or "").strip(),
        "source": str(raw.get("source") or "").strip(),
        "static": str(raw.get("static") or "pet.png").strip() or "pet.png",
        "walk": _normalize_walk(raw.get("walk")),
        "actions": actions,
    }


def load_appearance_config() -> dict:
    """读取 pet_actions.json；缺失 / 损坏时返回空配置（调用方自行回退）。"""
    try:
        with open(APPEARANCES_PATH, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        logger.warning("找不到桌宠外观配置：%s", APPEARANCES_PATH)
        raw = {}
    except Exception:
        logger.exception("读取桌宠外观配置失败：%s", APPEARANCES_PATH)
        raw = {}
    if not isinstance(raw, dict):
        raw = {}

    appearances = []
    for item in raw.get("appearances") or []:
        appearance = _normalize_appearance(item)
        if appearance is not None:
            appearances.append(appearance)
    default = str(raw.get("default") or "").strip()
    ids = {app["id"] for app in appearances}
    if default not in ids:
        default = appearances[0]["id"] if appearances else ""
    return {"default": default, "appearances": appearances}


def get_current_appearance(config: dict = None) -> dict:
    """按 pet_config.json 的 appearance 选择当前外观；无效时回退到默认 / 第一个。"""
    cfg = config or load_appearance_config()
    appearances = cfg.get("appearances") or []
    if not appearances:
        return None

    selected = ""
    try:
        selected = str(load_pet_config().get("appearance") or "").strip()
    except Exception:
        logger.debug("读取当前桌宠外观失败", exc_info=True)
    for appearance in appearances:
        if appearance["id"] == selected:
            return appearance
    default_id = cfg.get("default")
    for appearance in appearances:
        if appearance["id"] == default_id:
            return appearance
    return appearances[0]


def set_current_appearance(appearance_id: str) -> bool:
    """把选中的外观写进 pet_config.json。"""
    try:
        cfg = load_pet_config()
        cfg["appearance"] = str(appearance_id or "").strip()
        return save_pet_config(cfg)
    except Exception:
        logger.exception("保存当前桌宠外观失败")
        return False


def find_action(appearance: dict, action_id: str) -> dict:
    """在当前外观的 actions 里按 id 查找动作；没有则返回 None。"""
    if not appearance or not action_id:
        return None
    for action in appearance.get("actions") or []:
        if action.get("id") == action_id:
            return action
    return None
