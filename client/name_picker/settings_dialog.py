# -*- coding: utf-8 -*-
"""设置对话框：主窗口“开启动画”开关、防拖堂开关、按星期分组的下课时间、
按学科防拖堂（课程表 JSON）、要检测/结束的演示进程、下课后的默认行为
（保持安静页 / 模拟蓝屏 / 模拟进程异常）与延迟分钟数。"""
import json
import logging
import os

from PyQt5 import uic
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import QDialog, QMessageBox, QListWidgetItem

from .config import ui_path
from .dismiss import (
    load_dismiss_config, save_dismiss_config, parse_time,
    DEFAULT_PRESENTATION_PROCESSES, DEFAULT_DELAY_MINUTES,
    DEFAULT_KILL_PRESENTATION_PROCESSES,
    DEFAULT_DRAW_ANIMATION_ENABLED,
    BEHAVIOR_WINDOW, BEHAVIOR_BSOD, BEHAVIOR_WER,
    SUBJECT_SCHEDULE_PATH, load_subject_schedule_text, save_subject_schedule,
    normalize_subject_schedule, validate_subject_schedule,
)

SettingsUIForm, _ = uic.loadUiType(ui_path("settings_dialog.ui"))

logger = logging.getLogger(__name__)

# “填入示例”按钮使用的课程表示例
EXAMPLE_SUBJECT_SCHEDULE = {
    "语文": [
        {"weekday": "Mon", "time": "08:00-08:40"},
        {"weekday": "Wed", "time": "09:30-10:10"},
        {"weekday": "Fri", "time": "14:00-14:40"},
    ],
    "数学": [
        {"weekday": "Tue", "time": "08:50-09:30"},
        {"weekday": "Thu", "time": "10:20-11:00"},
    ],
}


def _format_schedule(schedule) -> str:
    return json.dumps(normalize_subject_schedule(schedule),
                      ensure_ascii=False, indent=2)


def _times_to_text(times) -> str:
    return "\n".join(str(x) for x in (times or []))


def _parse_times_from_text(text: str):
    """返回 (normalized_list, error_message)。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    normalized, seen = [], set()
    for ln in lines:
        t = parse_time(ln)
        if t is None:
            return None, f"时间格式不正确：{ln}（请使用 HH:MM，例如 17:30）"
        s = f"{t.hour:02d}:{t.minute:02d}"
        if s in seen:
            continue
        seen.add(s)
        normalized.append(s)
    return normalized, None


class SettingsDialog(QDialog, SettingsUIForm):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setupUi(self)

        cfg = load_dismiss_config()
        groups = cfg.get("dismiss_times") or {}

        self.enable_cb.setChecked(bool(cfg.get("enabled", True)))

        # 主窗口抽取的抽卡动画开关（桌宠快捷抽取不播放动画）
        animation_cb = getattr(self, "animation_cb", None)
        if animation_cb is not None:
            animation_cb.setChecked(bool(cfg.get(
                "draw_animation_enabled", DEFAULT_DRAW_ANIMATION_ENABLED,
            )))

        group_a = groups.get("group_a") or {}
        group_b = groups.get("group_b") or {}
        self.group_a_edit.setPlainText(_times_to_text(group_a.get("times", [])))
        self.group_b_edit.setPlainText(_times_to_text(group_b.get("times", [])))
        self.group_a_box.setTitle(str(group_a.get("label") or "周一 / 周三 / 周五 / 周六"))
        self.group_b_box.setTitle(str(group_b.get("label") or "周二 / 周四"))

        procs = cfg.get("presentation_processes") or list(DEFAULT_PRESENTATION_PROCESSES)
        self.proc_edit.setText(", ".join(procs))

        # 下课后的默认行为：window / bsod / wer
        behavior = str(cfg.get("behavior") or BEHAVIOR_WINDOW).strip().lower()
        radio = {
            BEHAVIOR_BSOD: getattr(self, "bsod_radio", None),
            BEHAVIOR_WER: getattr(self, "wer_radio", None),
        }.get(behavior)
        if radio is not None:
            radio.setChecked(True)
        elif getattr(self, "window_radio", None) is not None:
            self.window_radio.setChecked(True)

        # 防拖堂界面关闭后是否结束演示进程
        kill_cb = getattr(self, "kill_process_cb", None)
        if kill_cb is not None:
            kill_cb.setChecked(bool(cfg.get(
                "kill_presentation_processes",
                DEFAULT_KILL_PRESENTATION_PROCESSES,
            )))

        # 下课后延迟分钟数
        try:
            delay = int(cfg.get("delay_minutes", DEFAULT_DELAY_MINUTES))
        except (TypeError, ValueError):
            delay = DEFAULT_DELAY_MINUTES
        spin = getattr(self, "delay_spin", None)
        if spin is not None:
            spin.setValue(max(0, delay))

        # ---- 按学科防拖堂 ----
        self._subject_enabled = list(cfg.get("subject_dismiss_enabled") or [])
        # 直接显示文件原文（即使 JSON 有误也不丢内容），错误在刷新/保存时提示
        raw_schedule = load_subject_schedule_text()
        if raw_schedule.strip():
            self.subject_json_edit.setPlainText(raw_schedule)
        self._refresh_subject_list(initial=True, quiet=True)

        self.subject_refresh_btn.clicked.connect(self._refresh_subject_list)
        self.subject_example_btn.clicked.connect(self._fill_subject_example)
        self.subject_all_btn.clicked.connect(lambda: self._set_all_subjects(True))
        self.subject_none_btn.clicked.connect(lambda: self._set_all_subjects(False))

        # JSON 改动后自动同步学科列表（静默，不弹窗；保留已勾选状态）
        self._subject_sync_timer = QTimer(self)
        self._subject_sync_timer.setSingleShot(True)
        self._subject_sync_timer.setInterval(500)
        self._subject_sync_timer.timeout.connect(
            lambda: self._refresh_subject_list(quiet=True)
        )
        self.subject_json_edit.textChanged.connect(
            lambda: self._subject_sync_timer.start()
        )

        self.buttonBox.accepted.connect(self._on_accept)
        self.buttonBox.rejected.connect(self.reject)

    # ---------- 按学科防拖堂 ----------
    def _checked_subjects(self) -> list:
        return [
            self.subject_list.item(i).text()
            for i in range(self.subject_list.count())
            if self.subject_list.item(i).checkState() == Qt.Checked
        ]

    def _read_subject_json(self):
        """解析并校验课程表 JSON；返回 (schedule, error)。"""
        text = self.subject_json_edit.toPlainText().strip()
        if not text:
            return {}, None
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            return None, f"JSON 解析失败：第 {e.lineno} 行第 {e.colno} 列，{e.msg}。"
        return validate_subject_schedule(data)

    def _refresh_subject_list(self, *_args, initial=False, quiet=False):
        """按当前 JSON 重建学科多选列表，尽量保留已勾选状态。"""
        schedule, err = self._read_subject_json()
        if err:
            if quiet:
                self.subject_select_label.setText(
                    "课程表 JSON 有误，请修正后点“从 JSON 刷新学科”。"
                )
            else:
                QMessageBox.warning(self, "课程表格式错误", err)
            return False
        checked = set(self._subject_enabled)
        if not initial:
            checked |= set(self._checked_subjects())
        self.subject_list.clear()
        for subject, lessons in schedule.items():
            item = QListWidgetItem(subject)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if subject in checked else Qt.Unchecked)
            item.setToolTip("\n".join(
                f"{lesson.get('weekday', '')} {lesson.get('time', '')}".strip()
                for lesson in lessons
            ))
            self.subject_list.addItem(item)
        if schedule:
            self.subject_select_label.setText("下课时启用防拖堂的学科（可多选）：")
        else:
            self.subject_select_label.setText(
                "下课时启用防拖堂的学科（暂无学科：请填写上方 JSON 后点"
                "“从 JSON 刷新学科”）"
            )
        return True

    def _fill_subject_example(self):
        if self.subject_json_edit.toPlainText().strip():
            reply = QMessageBox.question(
                self, "填入示例",
                "将用示例课程表覆盖当前 JSON 内容，是否继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
        self.subject_json_edit.setPlainText(
            _format_schedule(EXAMPLE_SUBJECT_SCHEDULE)
        )
        self._refresh_subject_list()

    def _set_all_subjects(self, checked: bool):
        state = Qt.Checked if checked else Qt.Unchecked
        for i in range(self.subject_list.count()):
            self.subject_list.item(i).setCheckState(state)

    def _on_accept(self):
        times_a, err_a = _parse_times_from_text(self.group_a_edit.toPlainText())
        if err_a:
            QMessageBox.warning(self, "提示", f"[周一/周三/周五/周六] {err_a}")
            return
        times_b, err_b = _parse_times_from_text(self.group_b_edit.toPlainText())
        if err_b:
            QMessageBox.warning(self, "提示", f"[周二/周四] {err_b}")
            return

        schedule, err = self._read_subject_json()
        if err:
            QMessageBox.warning(self, "课程表格式错误", err)
            return

        # 列表可能还没跟上 JSON 的修改：先静默同步，保留已勾选状态
        listed = [self.subject_list.item(i).text()
                  for i in range(self.subject_list.count())]
        if listed != list(schedule):
            self._refresh_subject_list(quiet=True)

        checked_subjects = self._checked_subjects()
        missing = [s for s in checked_subjects if s not in schedule]
        if missing:
            QMessageBox.warning(
                self, "提示",
                "以下学科在课程表 JSON 中不存在：\n" + "、".join(missing),
            )
            return

        if not times_a and not times_b and not checked_subjects:
            QMessageBox.warning(
                self, "提示",
                "两组下课时间与按学科防拖堂不能同时为空。",
            )
            return

        proc_raw = self.proc_edit.text()
        procs = [p.strip() for p in proc_raw.replace(";", ",").split(",") if p.strip()]
        if not procs:
            QMessageBox.warning(self, "提示", "请至少填写一个要检测的进程名。")
            return

        cfg = load_dismiss_config()
        groups = cfg.get("dismiss_times") or {}

        # 保留原 label / days，只更新 times
        group_a = groups.get("group_a") or {}
        group_a.setdefault("label", "周一 / 周三 / 周五 / 周六")
        group_a.setdefault("days", [0, 2, 4, 5])
        group_a["times"] = times_a

        group_b = groups.get("group_b") or {}
        group_b.setdefault("label", "周二 / 周四")
        group_b.setdefault("days", [1, 3])
        group_b["times"] = times_b

        cfg["enabled"] = self.enable_cb.isChecked()
        cfg["dismiss_times"] = {"group_a": group_a, "group_b": group_b}
        cfg["presentation_processes"] = procs

        # 下课后的默认行为
        if getattr(self, "bsod_radio", None) is not None and self.bsod_radio.isChecked():
            cfg["behavior"] = BEHAVIOR_BSOD
        elif getattr(self, "wer_radio", None) is not None and self.wer_radio.isChecked():
            cfg["behavior"] = BEHAVIOR_WER
        else:
            cfg["behavior"] = BEHAVIOR_WINDOW

        # 防拖堂界面关闭后是否结束演示进程
        kill_cb = getattr(self, "kill_process_cb", None)
        cfg["kill_presentation_processes"] = (
            bool(kill_cb.isChecked()) if kill_cb is not None
            else DEFAULT_KILL_PRESENTATION_PROCESSES
        )

        # 延迟分钟数
        spin = getattr(self, "delay_spin", None)
        cfg["delay_minutes"] = int(spin.value()) if spin is not None else DEFAULT_DELAY_MINUTES

        animation_cb = getattr(self, "animation_cb", None)
        cfg["draw_animation_enabled"] = (
            bool(animation_cb.isChecked()) if animation_cb is not None
            else DEFAULT_DRAW_ANIMATION_ENABLED
        )

        # 按学科防拖堂：课程表写入 subject_schedule.json，勾选学科写入 dismiss_config
        if schedule or os.path.exists(SUBJECT_SCHEDULE_PATH):
            if not save_subject_schedule(schedule):
                logger.error("保存课程表失败（subject_schedule.json）")
                QMessageBox.warning(
                    self, "提示", "保存课程表失败（subject_schedule.json）。"
                )
                return
        cfg["subject_dismiss_enabled"] = checked_subjects

        cfg.pop("dismiss_time", None)

        if not save_dismiss_config(cfg):
            logger.error("保存防拖堂设置失败（dismiss_config.json）")
            QMessageBox.warning(self, "提示", "保存设置失败。")
            return
        logger.info(
            "保存设置：enabled=%s behavior=%s delay=%s 分钟 学科=%s 动画=%s",
            cfg.get("enabled"), cfg.get("behavior"), cfg.get("delay_minutes"),
            checked_subjects, cfg.get("draw_animation_enabled"),
        )
        self.accept()
