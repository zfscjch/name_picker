# -*- coding: utf-8 -*-
"""插件系统：从 plugins/ 目录动态加载 pick() 函数，并持久化启停状态。

插件接口约定（模块级）：

    PLUGIN_NAME = "插件名称"      # 可选，默认取文件名
    PRIORITY = 10                 # 可选，数值越大越先尝试
    DESCRIPTION = "插件说明"      # 可选

    def should_use(context) -> bool: ...
    def pick(candidates, k, context) -> list[str] | None: ...

管理界面可勾选启用/禁用插件，状态保存在 BASE_DIR/plugins_config.json。
"""
import json
import logging
import os
import sys
import importlib.util
from typing import List

from .config import BASE_DIR

logger = logging.getLogger(__name__)

PLUGIN_DIR = os.path.join(BASE_DIR, "plugins")
PLUGIN_CONFIG_PATH = os.path.join(BASE_DIR, "plugins_config.json")

EXAMPLE_PLUGIN_CODE = '''# -*- coding: utf-8 -*-
"""示例插件 —— 复制 / 修改本文件即可自定义抽取逻辑。"""
import random

PLUGIN_NAME = "示例插件（默认不生效）"
PRIORITY = 0
DESCRIPTION = "演示插件接口，默认不接管抽取"

def should_use(context):
    return False

def pick(candidates, k, context):
    return None
'''


class PluginEntry:
    def __init__(self, name, priority, path, filename, pick, should_use, description):
        self.name = name
        self.priority = priority
        self.path = path
        self.filename = filename
        self.pick = pick
        self.should_use = should_use
        self.description = description
        self.enabled = True


class PluginManager:
    def __init__(self, plugin_dir: str = PLUGIN_DIR, config_path: str = None):
        self.dir = plugin_dir
        self.config_path = config_path or os.path.join(
            os.path.dirname(os.path.abspath(plugin_dir)), "plugins_config.json"
        )
        self.plugins: List[PluginEntry] = []
        self.errors: List[str] = []
        self.disabled = set()
        self._snapshot = None
        self._prepare_dir()
        self._load_config()
        self.reload()

    # ---------- 目录 / 配置 ----------
    def _prepare_dir(self):
        try:
            os.makedirs(self.dir, exist_ok=True)
            example = os.path.join(self.dir, "example_plugin.py")
            if not os.path.exists(example):
                with open(example, "w", encoding="utf-8") as f:
                    f.write(EXAMPLE_PLUGIN_CODE)
        except Exception:
            pass
        if self.dir not in sys.path:
            sys.path.insert(0, self.dir)

    def _load_config(self):
        self.disabled = set()
        try:
            with open(self.config_path, encoding="utf-8") as f:
                data = json.load(f)
            disabled = data.get("disabled", []) if isinstance(data, dict) else []
            if isinstance(disabled, list):
                self.disabled = {str(x) for x in disabled if str(x).strip()}
        except FileNotFoundError:
            pass
        except Exception as e:
            logger.warning("读取插件配置失败：%s", e, exc_info=True)

    def save_config(self) -> bool:
        try:
            parent = os.path.dirname(os.path.abspath(self.config_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump({"disabled": sorted(self.disabled)}, f, ensure_ascii=False, indent=2)
            return True
        except Exception as e:
            logger.error("保存插件配置失败：%s", e, exc_info=True)
            return False

    def set_enabled(self, filename: str, enabled: bool) -> bool:
        """启用/禁用插件并立即保存，后续抽取按新状态执行。"""
        filename = str(filename or "")
        if not filename:
            return False
        found = False
        for entry in self.plugins:
            if entry.filename == filename:
                entry.enabled = bool(enabled)
                found = True
                break
        if enabled:
            self.disabled.discard(filename)
        else:
            self.disabled.add(filename)
        self.save_config()
        if found:
            logger.info("插件 %s 已%s", filename, "启用" if enabled else "禁用")
        return found

    def is_enabled(self, filename: str) -> bool:
        return filename not in self.disabled

    @property
    def enabled_plugins(self) -> List[PluginEntry]:
        return [p for p in self.plugins if p.enabled]

    # ---------- 扫描 / 加载 ----------
    def _scan(self) -> dict:
        snap = {}
        try:
            for fn in sorted(os.listdir(self.dir)):
                if not fn.endswith(".py") or fn.startswith("_"):
                    continue
                try:
                    snap[fn] = os.path.getmtime(os.path.join(self.dir, fn))
                except OSError:
                    pass
        except OSError:
            pass
        return snap

    def reload_if_changed(self) -> bool:
        if self._scan() != self._snapshot:
            self.reload()
            return True
        return False

    def reload(self):
        self._load_config()
        self._snapshot = self._scan()
        self.plugins = []
        self.errors = []
        for fn in self._snapshot:
            entry = self._load_one(fn)
            if entry is not None:
                entry.enabled = fn not in self.disabled
                self.plugins.append(entry)
        self.plugins.sort(key=lambda p: p.priority, reverse=True)

    def _load_one(self, filename: str):
        path = os.path.join(self.dir, filename)
        modname = "_name_picker_plugin_" + os.path.splitext(filename)[0]
        try:
            spec = importlib.util.spec_from_file_location(modname, path)
            if spec is None or spec.loader is None:
                return None
            module = importlib.util.module_from_spec(spec)
            sys.modules[modname] = module
            spec.loader.exec_module(module)

            pick = getattr(module, "pick", None)
            if not callable(pick):
                return None
            try:
                priority = float(getattr(module, "PRIORITY", 0) or 0)
            except (TypeError, ValueError):
                priority = 0.0
            should_use = getattr(module, "should_use", None)
            if not callable(should_use):
                should_use = None
            name = str(getattr(module, "PLUGIN_NAME", "") or os.path.splitext(filename)[0])
            desc = str(getattr(module, "DESCRIPTION", "") or "")
            return PluginEntry(name, priority, path, filename, pick, should_use, desc)
        except Exception as e:
            self.errors.append(f"{filename}: {type(e).__name__}: {e}")
            logger.warning("插件 %s 加载失败：%s", filename, e, exc_info=True)
            sys.modules.pop(modname, None)
            return None

    # ---------- 抽取 ----------
    def try_pick(self, candidates, k, context):
        if k <= 0 or not candidates:
            return None, None
        allowed = {c.get("name") for c in candidates}
        for entry in self.plugins:
            if not entry.enabled:
                continue
            if entry.should_use is not None:
                try:
                    if not entry.should_use(dict(context)):
                        continue
                except Exception as e:
                    logger.warning("插件 %s 的 should_use 异常：%s", entry.name, e)
                    continue
            try:
                raw = entry.pick([dict(c) for c in candidates], k, dict(context))
            except Exception as e:
                logger.warning("插件 %s 的 pick 异常：%s", entry.name, e)
                continue
            if raw is None:
                continue
            names = self._validate(raw, allowed, k)
            if names is None:
                continue
            return entry.name, names
        return None, None

    @staticmethod
    def _validate(raw, allowed, k):
        if not isinstance(raw, (list, tuple)):
            return None
        names = []
        for item in raw:
            if not isinstance(item, str):
                return None
            n = item.strip()
            if not n:
                return None
            names.append(n)
        if len(names) != k or len(set(names)) != k:
            return None
        for n in names:
            if n not in allowed:
                return None
        return names

    def status_text(self) -> str:
        if not self.plugins and not self.errors:
            return ""
        total = len(self.plugins)
        enabled = len(self.enabled_plugins)
        text = f"插件 {enabled}/{total} 启用" if total else "插件加载失败"
        if self.errors:
            text += f"（{len(self.errors)} 个加载失败）"
        return text
