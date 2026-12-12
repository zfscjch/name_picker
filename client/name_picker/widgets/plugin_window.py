# -*- coding: utf-8 -*-
"""插件管理窗口：查看、启用/禁用、重载插件，并管理抽取历史。"""
import logging
import os

from PyQt5 import uic
from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QDialog, QTableWidgetItem, QAbstractItemView, QHeaderView,
    QMessageBox, QDialogButtonBox,
)

from ..config import ui_path

PluginUIForm, _ = uic.loadUiType(ui_path("plugin_window.ui"))

logger = logging.getLogger(__name__)


class PluginWindow(QDialog, PluginUIForm):
    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.setupUi(self)
        self.owner = owner
        self._loading = False

        header = self.plugins_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        self.plugins_table.verticalHeader().setVisible(False)
        self.plugins_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.plugins_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.plugins_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.plugins_table.setAlternatingRowColors(True)
        self.plugins_table.itemChanged.connect(self._on_item_changed)
        self.plugins_table.itemSelectionChanged.connect(self._update_buttons)

        self.reload_btn.clicked.connect(self.reload_plugins)
        self.open_dir_btn.clicked.connect(self.open_plugin_dir)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.reset_history_btn.clicked.connect(self.reset_history)
        self.buttonBox.button(QDialogButtonBox.Close).setText("关闭")
        self.buttonBox.rejected.connect(self.accept)

        self._refresh()

    # ---------- 展示 ----------
    def _refresh(self, message: str = ""):
        manager = self.owner.plugin_manager
        self._loading = True
        try:
            self.plugins_table.setRowCount(len(manager.plugins))
            for row, entry in enumerate(manager.plugins):
                check = QTableWidgetItem()
                check.setFlags(
                    Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
                )
                check.setCheckState(Qt.Checked if entry.enabled else Qt.Unchecked)
                check.setData(Qt.UserRole, entry.filename)
                self.plugins_table.setItem(row, 0, check)

                name_item = QTableWidgetItem(entry.name)
                name_item.setToolTip(entry.path)
                self.plugins_table.setItem(row, 1, name_item)
                self.plugins_table.setItem(row, 2, QTableWidgetItem(f"{entry.priority:g}"))
                self.plugins_table.setItem(row, 3, QTableWidgetItem(entry.filename))
                self.plugins_table.setItem(row, 4, QTableWidgetItem(entry.description))
        finally:
            self._loading = False

        total = len(manager.plugins)
        enabled = len(manager.enabled_plugins)
        status = f"共 {total} 个插件，已启用 {enabled} 个"
        if message:
            status += f" | {message}"
        self.status_label.setText(status)

        if manager.errors:
            self.errors_edit.setPlainText("\n".join(manager.errors))
        else:
            self.errors_edit.setPlainText("无")
        self.open_dir_btn.setToolTip(manager.dir)

        self._update_history()
        self._update_buttons()

    def _update_history(self):
        counts = getattr(self.owner, "history_counts", {}) or {}
        total = 0
        people = 0
        for value in counts.values():
            try:
                value = int(value)
            except (TypeError, ValueError):
                continue
            if value > 0:
                total += value
                people += 1
        if total:
            self.history_label.setText(
                f"已记录 {total} 次抽取，覆盖 {people} 人。"
                "次数越多的同学会被 SecRandom 动态降低权重。"
            )
        else:
            self.history_label.setText(
                "暂无抽取历史；插件会回退到候选人自带的权重。"
            )
        self.reset_history_btn.setEnabled(total > 0)

    def _update_buttons(self):
        row = self.plugins_table.currentRow()
        self.edit_btn.setEnabled(row >= 0)

    # ---------- 交互 ----------
    def _on_item_changed(self, item):
        if self._loading or item is None or item.column() != 0:
            return
        filename = item.data(Qt.UserRole)
        if not filename:
            return
        enabled = item.checkState() == Qt.Checked
        self.owner.plugin_manager.set_enabled(filename, enabled)

        total = len(self.owner.plugin_manager.plugins)
        active = len(self.owner.plugin_manager.enabled_plugins)
        action = "已启用" if enabled else "已禁用"
        self.status_label.setText(f"共 {total} 个插件，已启用 {active} 个 | {filename} {action}")
        try:
            self.owner._refresh_status()
        except Exception:
            pass

    def reload_plugins(self):
        try:
            self.owner.plugin_manager.reload()
        except Exception as e:
            logger.exception("重新加载插件失败")
            QMessageBox.critical(self, "重新加载失败", f"{type(e).__name__}: {e}")
            return
        logger.info("重新加载插件：%d 个可用，%d 个失败",
                    len(self.owner.plugin_manager.plugins),
                    len(self.owner.plugin_manager.errors))
        self._refresh("已重新加载")
        try:
            self.owner._refresh_status()
        except Exception:
            pass

    def open_plugin_dir(self):
        path = self.owner.plugin_manager.dir
        try:
            os.makedirs(path, exist_ok=True)
        except Exception:
            pass
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            QMessageBox.information(self, "插件目录", path)

    def _selected_filename(self):
        row = self.plugins_table.currentRow()
        if row < 0:
            return None
        item = self.plugins_table.item(row, 0)
        if item is None:
            return None
        return item.data(Qt.UserRole)

    def edit_selected(self):
        filename = self._selected_filename()
        if not filename:
            QMessageBox.information(self, "提示", "请先选中一个插件。")
            return
        path = os.path.join(self.owner.plugin_manager.dir, filename)
        if not os.path.exists(path):
            QMessageBox.warning(self, "提示", f"插件文件不存在：\n{path}")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            QMessageBox.information(self, "插件文件", path)

    def reset_history(self):
        if QMessageBox.question(
            self, "确认", "确定清空所有姓名的抽取历史吗？\n名单和权重不会受影响。"
        ) != QMessageBox.Yes:
            return
        self.owner.reset_draw_history()
        self._update_history()
        self.status_label.setText(self.status_label.text() + " | 抽取历史已清空")
