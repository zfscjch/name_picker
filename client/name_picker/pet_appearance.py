# -*- coding: utf-8 -*-
"""桌宠外观与动作配置：读取 client/pets/pet_actions.json，并记住当前选择的外观。

文件结构（字段都可省略）：

```
{
  "version": 3,
  "default": "deepseek-chibi",
  "appearances": [
    {
      "id": "deepseek-chibi",
      "name": "DeepSeek 蓝色大肥鱼 · Q 版",
      "pet_action": "pet_actions_deepseek_chibi.webp",  # 动作表（相对 pets/）
      "source": "name_picker_skin/llm-pet/pets/deepseek-chibi/spritesheet.webp",
      "static": "pet.png",                 # 可选：动作表缺失时的静态兜底图（相对 pets/）
      "walk": {
        "right_row": 1,                    # 干净的朝右行走原画；朝左由它水平镜像
        "frames": 8, "frame_ms": 80,       # 取该行前多少格、回退用的每帧毫秒
        "frame_order": [7, 2, 0, 4, 5, 1, 3, 6],  # 按人体步行周期重排，引用上行前8格
        "stride_px": 168,                  # 一个完整步态循环前进的像素数
        "speed_factor": 2.4,               # 该外观对 walk_speed 的速度倍率
        "bob_px": 0, "bob_count": 0        # 可选的步态上下起伏
      },
      "actions": [
        {
          "id": "wave",
          "name": "招手",
          "row": 3, "frames": 4, "interval_ms": 130,
          "loop": false
        }
      ]
    }
  ]
}
```

动作字段说明：
- ``row`` / ``frames`` / ``interval_ms``：动作表里这一动作占哪一行、前多少格、每帧毫秒数。
- 行走帧同样从 ``pet_action`` 指向的动作表里按行切出，不再使用独立的 SVG / PNG 行走素材。
- ``walk.row`` 是朝左的原始行，``walk.right_row`` 是朝右的原始行。只写其中一行时，
  另一方向由这一行水平镜像得到；六套内置皮肤只保留干净的朝右行，朝左使用它的镜像，
  避免左向原画里的肢体不一致、拉伸和残影。
- ``walk.stride_px`` > 0 时按实际位移推进步态：每个完整循环恰好走这么多屏幕像素，
  直行、斜走、加速和安静模式都不会让脚步与位移脱节。``speed_factor`` 是外观自带的
  速度倍率（例如把用户配置的 ``walk_speed`` 换算成适合这组动作的节奏）。
  不写 ``stride_px`` 时仍按 ``frame_ms`` 的定时步态播放，兼容旧配置。
- ``walk.frame_order`` 是行走帧的播放顺序（0 起，对应从行走行切出的原始帧）。
  它可以只取其中几帧来缩短循环，例如只用一组接触/摆腿帧；省略或非法时按原顺序。
  这里只重排行走帧，不改动作表里的像素和动作行定义。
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

PET_ASSET_DIR = "pets"
APPEARANCES_PATH = ui_path(PET_ASSET_DIR, "pet_actions.json")


def pet_asset_path(filename: str) -> str:
    """把外观配置里的相对资源名解析到独立的 pets 资源目录。"""
    filename = str(filename or "").strip()
    return ui_path(PET_ASSET_DIR, filename) if filename else ""


def _as_int(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _optional_row(value):
    if value is None or str(value).strip() == "":
        return None
    row = _as_int(value, None)
    return row if row is not None and row >= 0 else None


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
    row = _optional_row(raw.get("row"))
    right_row = _optional_row(raw.get("right_row"))
    frames = max(0, _as_int(raw.get("frames"), 0))
    if (row is None and right_row is None) or frames <= 0:
        row = None
        right_row = None
        frames = 0
    frame_order = []
    order_raw = raw.get("frame_order")
    if frames > 0 and isinstance(order_raw, (list, tuple)):
        parsed = [_as_int(item, None) for item in order_raw]
        if (
            parsed
            and all(index is not None and 0 <= index < frames for index in parsed)
            and len(set(parsed)) == len(parsed)
        ):
            frame_order = parsed
    return {
        "row": row,
        "right_row": right_row,
        "frames": frames,
        "frame_ms": max(5.0, _as_float(raw.get("frame_ms"), 150.0)),
        "frame_order": frame_order,
        "stride_px": max(0.0, _as_float(raw.get("stride_px"), 0.0)),
        "speed_factor": max(0.01, _as_float(raw.get("speed_factor"), 1.0)),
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
        # 静态兜底图已不再随包携带；保留可选字段，方便自定义外观放到 pets/ 中。
        "static": str(raw.get("static") or "").strip(),
        "walk": _normalize_walk(raw.get("walk")),
        "actions": actions,
    }


def load_appearance_config() -> dict:
    """读取 pets/pet_actions.json；缺失 / 损坏时返回空配置（调用方自行回退）。"""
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
