# -*- coding: utf-8 -*-
"""兼容入口：仍可用 `python name_picker.py` 启动，实现全部在 name_picker/ 包内。"""
import sys


def main():
    if "--version" in sys.argv[1:]:
        from name_picker import __version__
        print(f"v{__version__}")
        return

    # 日志要在 QApplication / 主窗口之前初始化，才能兜住启动阶段的异常
    from name_picker.log import log_startup_info, setup_logging

    setup_logging()
    log_startup_info()

    from name_picker.config import app_icon
    from name_picker.main_window import NamePickerUI
    from PyQt5.QtWidgets import QApplication
    app = QApplication(sys.argv)
    # 应用级图标：任务栏 / 未单独设置图标的子窗口都会使用它
    app.setWindowIcon(app_icon())

    app.setQuitOnLastWindowClosed(False)
    w = NamePickerUI()
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
