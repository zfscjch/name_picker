# -*- coding: utf-8 -*-
"""弹出菜单（QMenu）统一外观：桌宠右键菜单、系统托盘菜单、主窗口菜单共用。"""
from PyQt5.QtCore import Qt

MENU_QSS = """
QMenu {
    background-color: #ffffff;
    border: 1px solid #dbe5f1;
    border-radius: 12px;
    padding: 6px;
    color: #33404f;
    font-size: 13px;
}
QMenu::item {
    background-color: transparent;
    color: #33404f;
    padding: 8px 28px 8px 14px;
    margin: 1px 2px;
    border-radius: 8px;
}
QMenu::item:selected {
    background-color: #eef5ff;
    color: #1a73e8;
}
QMenu::item:disabled {
    background-color: transparent;
    color: #b3bfcc;
}
QMenu::separator {
    height: 1px;
    background-color: #e6edf6;
    margin: 6px 10px;
}
"""


def apply_menu_style(menu):
    """给 QMenu 套上统一的圆角浅色样式（透明背景让圆角不出现黑边）。"""
    if menu is None:
        return menu
    menu.setAttribute(Qt.WA_TranslucentBackground, True)
    menu.setWindowFlags(
        menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
    )
    menu.setStyleSheet(MENU_QSS)
    return menu
