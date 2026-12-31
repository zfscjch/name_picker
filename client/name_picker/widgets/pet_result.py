# -*- coding: utf-8 -*-
"""桌宠抽名结果对话框（置顶、非模态、可复用）。

对话框不会阻塞桌宠：弹出后仍可点击桌宠再次抽取，也可以直接点对话框里的
「再抽一次」；新结果会更新在同一个对话框里，不需要先关闭它。
"""
from typing import List

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QDialogButtonBox,
)


class PetResultDialog(QDialog):
    """桌宠抽名结果对话框（置顶、非模态）。"""

    draw_requested = pyqtSignal()

    def __init__(self, names: List[str] = None, plugin_name: str = None, message: str = None):
        super().__init__(None, Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("点名结果")
        self.setMinimumWidth(380)
        self.setModal(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)

        self.title_label = QLabel("🎉 抽中啦")
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setStyleSheet("font-size: 20px; font-weight: bold; color: #1a73e8;")
        layout.addWidget(self.title_label)

        self.name_label = QLabel()
        self.name_label.setAlignment(Qt.AlignCenter)
        self.name_label.setWordWrap(True)
        layout.addWidget(self.name_label)

        self.plugin_label = QLabel()
        self.plugin_label.setAlignment(Qt.AlignCenter)
        self.plugin_label.setStyleSheet("color: #8a8a8a; font-size: 12px;")
        layout.addWidget(self.plugin_label)

        btns = QDialogButtonBox(QDialogButtonBox.Ok)
        btns.button(QDialogButtonBox.Ok).setText("好的")
        self.again_button = btns.addButton("再抽一次", QDialogButtonBox.ActionRole)
        self.again_button.setDefault(False)
        self.again_button.setAutoDefault(False)
        btns.accepted.connect(self.accept)
        self.again_button.clicked.connect(self.draw_requested.emit)
        layout.addWidget(btns)

        if names is not None or message is not None:
            self.set_result(names or [], plugin_name, message)

    def set_result(self, names: List[str], plugin_name: str = None, message: str = None):
        """更新对话框内容（复用于下一次抽取，不创建新窗口）。"""
        names = [str(name) for name in (names or [])]
        if names:
            self.title_label.setText("🎉 抽中啦")
            text = "\n".join(names)
            size = 46 if len(names) == 1 else (32 if len(names) <= 3 else 22)
        else:
            self.title_label.setText("🤔 提示")
            text = message or "（名单为空或全部权重为 0）"
            size = 16
        self.name_label.setText(text)
        self.name_label.setStyleSheet(
            f"font-size: {size}px; font-weight: bold; color: #0b5cad;"
            "background: #eef5ff; border-radius: 10px; padding: 18px 10px;"
        )
        self.plugin_label.setVisible(bool(plugin_name))
        if plugin_name:
            self.plugin_label.setText(f"由插件「{plugin_name}」抽取")
        self.adjustSize()
