# -*- coding: utf-8 -*-
"""主界面（抽取）。"""
import logging
import os
import re
from typing import List

from PyQt5 import uic
from PyQt5.QtCore import Qt, QTimer, QUrl, QPoint, QT_VERSION_STR, PYQT_VERSION_STR
from PyQt5.QtGui import QDesktopServices, QFont, QFontMetrics, QTextCursor
from PyQt5.QtWidgets import (
    QMainWindow, QMessageBox, QProgressDialog, QListWidgetItem, QApplication, QDialog,
    QSystemTrayIcon, QMenu, QAction,
)

from .config import (
    DEFAULT_GROUP, DEFAULT_WEIGHT, CURRENT_VERSION, BASE_DIR, ui_path,
    ensure_default_configs, app_icon, REPORT_ISSUE_URL,
)
from .log import log_file_path, resolve_log_dir
from .menu_style import apply_menu_style
from .utils import weighted_sample
from .plugins import PluginManager
from .updater import UpdateChecker, UpdateDownloader, launch_updater
from .widgets.fish_pet import FishPet
from .widgets.admin_window import AdminWindow
from .widgets.draw_animation import CardDrawAnimation, DRAW_ANIMATION_DURATION
from .dismiss import (
    DismissGuard, load_dismiss_config, DEFAULT_DRAW_ANIMATION_ENABLED,
)

MainUIForm, _ = uic.loadUiType(ui_path("main_window.ui"))

logger = logging.getLogger(__name__)


class NamePickerUI(QMainWindow, MainUIForm):
    def __init__(self):
        super().__init__()
        self.setupUi(self)

        # 打包后 .ui 里的相对图标路径会按工作目录解析而失效，
        # 这里统一用 _MEIPASS/BASE_DIR 的绝对路径设置窗口图标（标题栏 + 任务栏）
        icon = app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)

        # 首次运行没有配置文件时，自动生成默认的 pet_config.json / dismiss_config.json
        ensure_default_configs()

        # .ui 中显示区的完整样式（边框、圆角、滚动条等）
        self._display_base_qss = self.display.styleSheet()
        # 字号不再写死成 48/36/28px：抽取时按“结果人数 + 结果区实际高度”自适应，
        # 保证抽到的人能一次全部看到（窗口较小时原来 5 个人只显示得下 3 个）。
        self._display_qss = re.sub(
            r"font-size:\s*\d+px;", "", self._display_base_qss, count=1,
        )
        self.display.setStyleSheet(self._display_qss)
        self._display_min_font = 14
        self._display_max_font = 72

        self.records: List[dict] = []
        self.data_path = os.path.join(BASE_DIR, "name_picker_data.json")
        # 每个姓名的累计抽取次数，供 SecRandom 等需要历史数据的插件使用。
        self.history_counts = {}

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._anim_tick)
        self._anim_final: List[str] = []
        self._anim_ticks = 0
        self._card_overlay = None
        # 兜底定时器：动画定时器万一没能收尾（事件循环被占用 / 被意外停掉），
        # 也一定会把按钮从“抽取中…”恢复回来，避免界面卡死。
        self._anim_watchdog = QTimer(self)
        self._anim_watchdog.setSingleShot(True)
        self._anim_watchdog.timeout.connect(self._force_finish_animation)

        self._progress_dialog = None
        self._downloader = None
        self._update_cancelled = False
        self._manual_check = False        # 本次检查是否由“帮助 → 检查更新”发起
        self._update_found = False        # 本次检查是否发现新版本
        self._check_error = False         # 本次检查是否出错（避免再提示“已是最新”）

        self._pet: FishPet = None
        # 由原始桌宠右键菜单创建的运行时克隆体，各自拥有独立外观和定时器。
        self._pet_clones: List[FishPet] = []
        self._shutting_down = False

        # 桌宠隐藏与系统托盘
        self._pets_hidden_by_user = False
        self._tray_icon = None
        self._tray_menu = None
        self._tray_toggle_action = None

        self.plugin_manager = PluginManager()
        logger.info("插件加载完成：%d 个可用，%d 个失败",
                    len(self.plugin_manager.plugins),
                    len(self.plugin_manager.errors))
        for error in self.plugin_manager.errors:
            logger.warning("插件加载失败：%s", error)
        self._last_plugin = None
        self._base_title = self.windowTitle()

        self.mode_combo.addItem("全局抽取", "all")
        self.mode_combo.addItem("组内抽取", "single")
        self.mode_combo.addItem("多组抽取", "multi")

        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.draw_btn.clicked.connect(self.draw)
        self.clear_result_btn.clicked.connect(self.display.clear)
        self.admin_btn.clicked.connect(self.open_admin_window)
        plugin_btn = getattr(self, "plugin_btn", None)
        if plugin_btn is not None:
            plugin_btn.clicked.connect(self.open_plugin_window)

        self.display.setAlignment(Qt.AlignCenter)

        self._on_mode_changed()
        self._auto_load()

        self.update_checker = UpdateChecker()
        self.update_checker.update_available.connect(self._on_update_available)
        self.update_checker.start()

        self._init_pet()
        self._init_tray()

        self.dismiss_guard = DismissGuard(self)
        self.dismiss_guard.start()
        self._init_menus()

    def _init_menus(self):
        # ---- 设置菜单 ----
        action = getattr(self, "actionDismissSettings", None)
        if action is not None:
            action.triggered.connect(self.open_settings_dialog)
        else:
            try:
                menu = self.menuBar().addMenu("设置(&S)")
                menu.addAction("设置…").triggered.connect(self.open_settings_dialog)
            except Exception:
                pass

        plugin_action = getattr(self, "actionPluginManager", None)
        if plugin_action is not None:
            plugin_action.triggered.connect(self.open_plugin_window)
        else:
            try:
                menu = self.menuBar().addMenu("插件(&P)")
                menu.addAction("插件管理…").triggered.connect(self.open_plugin_window)
            except Exception:
                pass

        # ---- 帮助 / 版本菜单 ----
        # 帮助菜单中固定包含：报告问题、检查更新…、版本信息…
        help_menu = getattr(self, "menuHelp", None)
        check_update = getattr(self, "actionCheckUpdate", None)
        about = getattr(self, "actionAbout", None)

        if help_menu is None:
            try:
                help_menu = self.menuBar().addMenu("帮助(&H)")
            except Exception:
                help_menu = None

        # 帮助 → 报告问题：打开官网反馈页面
        report = getattr(self, "actionReportIssue", None)
        if report is None and help_menu is not None:
            report = help_menu.addAction("报告问题")
        if report is not None:
            report.triggered.connect(self._open_report_issue)

        if check_update is None and help_menu is not None:
            check_update = help_menu.addAction("检查更新…")
        if check_update is not None:
            check_update.triggered.connect(self._check_update)

        if about is None and help_menu is not None:
            about = help_menu.addAction("版本信息…")
        if about is not None:
            about.triggered.connect(self.show_about_dialog)

        # 帮助 → 打开日志文件夹：打包后没有控制台，方便用户把日志发回来
        open_log = getattr(self, "actionOpenLogFolder", None)
        if open_log is None and help_menu is not None:
            open_log = help_menu.addAction("打开日志文件夹")
        if open_log is not None:
            open_log.triggered.connect(self._open_log_folder)

    def _open_log_folder(self):
        """打开日志所在文件夹（“帮助 → 打开日志文件夹”）。"""
        path = resolve_log_dir()
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            QMessageBox.information(
                self, "日志",
                f"无法自动打开文件夹，请手动访问：\n{path}",
            )

    def _open_report_issue(self):
        """打开官网反馈页面（“帮助 → 报告问题”）。"""
        if not QDesktopServices.openUrl(QUrl(REPORT_ISSUE_URL)):
            QMessageBox.information(
                self, "报告问题",
                f"无法自动打开浏览器，请手动访问：\n{REPORT_ISSUE_URL}",
            )

    def _check_update(self):
        """手动检查更新（“帮助 → 检查更新…”）。"""
        if self.update_checker is not None and self.update_checker.isRunning():
            QMessageBox.information(self, "检查更新", "正在检查更新，请稍候…")
            return

        self._manual_check = True
        self._update_found = False
        self._check_error = False
        logger.info("手动检查更新")
        try:
            self.status_label.setText("正在检查更新…")
        except Exception:
            pass

        # QThread 不能重复 run()，每次手动检查都新建一个实例
        checker = UpdateChecker()
        checker.update_available.connect(self._on_update_available)
        checker.error_occurred.connect(self._on_check_update_error)
        checker.finished.connect(self._on_check_update_finished)
        self.update_checker = checker
        checker.start()

    def _on_check_update_error(self, err):
        if not self._manual_check:
            return
        logger.warning("检查更新失败：%s", err)
        self._check_error = True
        try:
            self._refresh_status()
        except Exception:
            pass
        QMessageBox.warning(self, "检查更新", f"检查更新失败：\n{err}")

    def _on_check_update_finished(self):
        if not self._manual_check:
            return
        self._manual_check = False
        try:
            self._refresh_status()
        except Exception:
            pass
        if self._update_found or self._check_error:
            return
        QMessageBox.information(
            self, "检查更新", f"当前已是最新版本（v{CURRENT_VERSION}）。"
        )

    def show_about_dialog(self):
        """显示当前版本与运行环境信息。"""
        import sys
        frozen = getattr(sys, "frozen", False)
        lines = [
            "随机点名器（分组版 + 桌宠）",
            "",
            f"当前版本：v{CURRENT_VERSION}",
            f"Python：{sys.version.split()[0]}",
            f"Qt：{QT_VERSION_STR} / PyQt：{PYQT_VERSION_STR}",
            f"运行方式：{'打包版（frozen）' if frozen else '源码运行'}",
            f"日志文件：{log_file_path()}",
        ]
        QMessageBox.information(self, "版本信息", "\n".join(lines))

    def open_settings_dialog(self):
        from .settings_dialog import SettingsDialog
        dlg = SettingsDialog(self)
        if dlg.exec_() == QDialog.Accepted:
            logger.info("设置已更新")
            try:
                self.dismiss_guard.reload_config()
            except Exception:
                logger.exception("重新载入防拖堂配置失败")

    # ---------- 桌宠 ----------
    def _init_pet(self):
        try:
            self._pet = FishPet(self)
            self._pet.hide()
        except Exception:
            logger.exception("初始化桌宠失败")
            self._pet = None

        try:
            from .autostart import ensure_autostart
            ensure_autostart()
        except Exception:
            pass

    # ---------- 桌宠隐藏 / 系统托盘 ----------
    def _init_tray(self):
        """创建系统托盘图标：右键菜单只有「隐藏/显示桌宠」与「退出程序」。"""
        try:
            tray = QSystemTrayIcon(app_icon(), self)
            tray.setToolTip("随机点名器 — 桌宠")
            menu = QMenu(self)
            apply_menu_style(menu)
            self._tray_toggle_action = QAction("隐藏桌宠", menu)
            self._tray_toggle_action.triggered.connect(self.toggle_pets_visibility)
            menu.addAction(self._tray_toggle_action)
            menu.addSeparator()
            act_quit = QAction("退出程序", menu)
            act_quit.triggered.connect(self.shutdown_app)
            menu.addAction(act_quit)
            tray.setContextMenu(menu)
            tray.activated.connect(self._on_tray_activated)
            self._tray_menu = menu
            self._tray_icon = tray
            self._update_tray_menu()
            if QSystemTrayIcon.isSystemTrayAvailable():
                tray.show()
            else:
                logger.warning("系统托盘不可用，隐藏桌宠后将显示主窗口")
        except Exception:
            logger.exception("初始化系统托盘失败")
            self._tray_icon = None

    def _any_pet_visible(self) -> bool:
        return any(pet is not None and pet.isVisible() for pet in self._all_pets())

    def _update_tray_menu(self):
        if self._tray_toggle_action is not None:
            self._tray_toggle_action.setText(
                "隐藏桌宠" if self._any_pet_visible() else "显示桌宠"
            )
        # 开机自启时托盘可能晚于本程序就绪，这里补一次显示
        if (
            self._tray_icon is not None
            and not self._tray_icon.isVisible()
            and QSystemTrayIcon.isSystemTrayAvailable()
        ):
            self._tray_icon.show()

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            # 左键单击托盘图标：在显示 / 隐藏桌宠之间切换
            self.toggle_pets_visibility()

    def toggle_pets_visibility(self):
        if self._any_pet_visible():
            self.hide_all_pets()
        else:
            self.show_all_pets()

    def hide_all_pets(self):
        """隐藏所有桌宠（原始 + 克隆体），只保留系统托盘图标。"""
        self._pets_hidden_by_user = True
        for pet in self._all_pets():
            try:
                pet.hide_all_ui()
                pet.hide()
            except Exception:
                logger.exception("隐藏桌宠失败")
        self._update_tray_menu()
        logger.info("已隐藏桌宠，托盘图标保持可用")
        if not self._shutting_down and (
            self._tray_icon is None or not QSystemTrayIcon.isSystemTrayAvailable()
        ):
            # 没有托盘时不要把窗口藏到用户找不到的地方
            self.show()
            self.raise_()
            self.activateWindow()

    def show_all_pets(self):
        """从托盘恢复桌宠显示。"""
        if self._shutting_down:
            return
        self._pets_hidden_by_user = False
        if self.isVisible():
            # 主窗口隐藏时由 hideEvent 显示桌宠（与原有切换逻辑一致）
            self.hide()
        else:
            for pet in self._all_pets():
                try:
                    if not pet.isVisible():
                        pet.show()
                    pet.raise_()
                except Exception:
                    logger.exception("显示桌宠失败")
        self._update_tray_menu()

    def _all_pets(self):
        """原始桌宠在前，随后是所有仍在运行的克隆体。"""
        pets = []
        if self._pet is not None:
            pets.append(self._pet)
        pets.extend(pet for pet in getattr(self, "_pet_clones", []) if pet is not None)
        return pets

    def _next_clone_position(self, source) -> QPoint:
        """在桌宠周围找一个不与现有窗口完全重合、且不越出屏幕的位置。"""
        screen = QApplication.primaryScreen().availableGeometry()
        max_x = max(screen.left(), screen.right() - source.width())
        max_y = max(screen.top(), screen.bottom() - source.height())
        occupied = {(pet.x(), pet.y()) for pet in self._all_pets()}
        step = max(24, min(source.width(), source.height()) // 4)
        for ring in range(1, 9):
            for sx, sy in ((1, 1), (-1, -1), (-1, 1), (1, -1)):
                x = min(max(source.x() + sx * step * ring, screen.left()), max_x)
                y = min(max(source.y() + sy * step * ring, screen.top()), max_y)
                if (x, y) not in occupied:
                    return QPoint(x, y)
        return QPoint(
            min(max(source.x(), screen.left()), max_x),
            min(max(source.y(), screen.top()), max_y),
        )

    def create_pet_clone(self, source):
        """克隆一只桌宠：复制当前外观，但后续换装只影响这个新实例。"""
        if self._shutting_down or source is None or source not in self._all_pets():
            return None
        appearance_id = (source._appearance or {}).get("id")
        clone = FishPet(
            self,
            is_clone=True,
            appearance_id=appearance_id,
            position=self._next_clone_position(source),
        )
        self._pet_clones.append(clone)
        clone.show()
        clone.raise_()
        self._update_tray_menu()
        logger.info(
            "创建桌宠克隆体：外观=%s，当前共有 %d 个克隆体",
            appearance_id or "-", len(self._pet_clones),
        )
        return clone

    def remove_pet_clone(self, pet) -> bool:
        """删除指定克隆体；只关它自己的窗口和定时器，原始桌宠不受影响。"""
        clones = getattr(self, "_pet_clones", [])
        try:
            clones.remove(pet)
        except ValueError:
            return False
        logger.info("删除桌宠克隆体：剩余 %d 个克隆体", len(clones))
        try:
            pet.hide_all_ui()
        except Exception:
            logger.exception("清理克隆体界面失败")
        try:
            pet.close()
        except Exception:
            logger.exception("关闭克隆体窗口失败")
        pet.deleteLater()
        self._update_tray_menu()
        return True

    def _pet_say(self, text, duration=5):
        """供插件调用的气泡接口。"""
        if self._pet:
            self._pet.show_bubble(text, duration)

    def showEvent(self, event):
        super().showEvent(event)
        for pet in self._all_pets():
            if pet.isVisible():
                pet.hide_all_ui()
                pet.hide()
        # 自愈：动画早已结束、按钮却还停在“抽取中…”时，重新显示窗口即恢复
        self._recover_draw_button()
        self._update_tray_menu()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 窗口大小变化后重新排版结果，保证名字始终完整可见
        if self._anim_timer.isActive():
            if self._card_overlay is not None:
                self._card_overlay.sync_geometry()
            return
        text = self.display.toPlainText()
        if text.strip():
            self._apply_display_style(text)
            self._scroll_display_to_top()

    def _recover_draw_button(self):
        if self.draw_btn.isEnabled() or self._anim_timer.isActive():
            return
        logger.warning(
            "检测到按钮停在“抽取中…”，已自动恢复（ticks=%s）", self._anim_ticks,
        )
        self._finish_animation()

    def hideEvent(self, event):
        super().hideEvent(event)
        if self._shutting_down or self._pet is None:
            return
        if self._pets_hidden_by_user:
            self._update_tray_menu()
            return
        for pet in self._all_pets():
            if not pet.isVisible():
                pet.show()
            pet.raise_()
        self._update_tray_menu()

    def shutdown_app(self):
        self._shutting_down = True
        logger.info("应用退出")
        try:
            if self._tray_icon is not None:
                self._tray_icon.hide()
        except Exception:
            pass
        try:
            if getattr(self, "dismiss_guard", None) is not None:
                self.dismiss_guard.stop()
                self.dismiss_guard.close_silence_window()
        except Exception:
            pass
        for pet in self._all_pets():
            try:
                pet.hide_all_ui()
                pet.close()
            except Exception:
                logger.exception("关闭桌宠失败")
        self._pet_clones.clear()
        self._cleanup_threads()
        QApplication.quit()

    def _cleanup_threads(self):
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        if self._anim_watchdog.isActive():
            self._anim_watchdog.stop()
        self._dispose_card_overlay()
        # 兜底：动画定时器被停掉后按钮不能留在“抽取中…”，否则界面再也抽不了
        if not self.draw_btn.isEnabled():
            self.draw_btn.setEnabled(True)
            self.draw_btn.setText("开始抽取")
        try:
            if self.update_checker and self.update_checker.isRunning():
                # 网络异常时 QThread 可能挂很久；等不到就直接终止，避免退出崩溃
                if not self.update_checker.wait(2000):
                    self.update_checker.terminate()
                    self.update_checker.wait(1000)
        except RuntimeError:
            pass
        try:
            if self._downloader and self._downloader.isRunning():
                self._downloader.cancel()
                if not self._downloader.wait(1000):
                    self._downloader.terminate()
                    self._downloader.wait(1000)
        except RuntimeError:
            pass

    # ---------- 自动更新 ----------
    def _on_mode_changed(self, _=None):
        mode = self.mode_combo.currentData()
        self.single_row.setVisible(mode == "single")
        self.multi_widget.setVisible(mode == "multi")
        if mode == "multi":
            # 列表首次显示时 Qt 才创建滚动条，重新应用一次样式表让滚动条也走 QSS
            self.multi_list.setStyleSheet(self.multi_list.styleSheet())

    def _on_update_available(self, version, url, changelog):
        self._update_found = True
        logger.info("发现新版本：v%s", version)
        msg = f"发现新版本: v{version}\n\n更新说明:\n{changelog}\n\n是否立即下载并安装更新？"
        reply = QMessageBox.question(
            self, "发现更新", msg,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if reply != QMessageBox.Yes:
            return

        import sys
        if not getattr(sys, "frozen", False) or os.name != "nt":
            if url:
                QDesktopServices.openUrl(QUrl(url))
            QMessageBox.information(self, "提示", "当前以源码方式运行，无法自动替换。")
            return

        if not url:
            QMessageBox.warning(self, "提示", "服务端未提供下载链接。")
            return

        self._start_auto_update(url)

    def _start_auto_update(self, url):
        self._update_cancelled = False
        self._progress_dialog = QProgressDialog("正在下载更新…", "取消", 0, 100, self)
        self._progress_dialog.setWindowTitle("自动更新")
        self._progress_dialog.setWindowModality(Qt.WindowModal)
        self._progress_dialog.setMinimumDuration(0)
        self._progress_dialog.setAutoClose(False)
        self._progress_dialog.setAutoReset(False)
        self._progress_dialog.canceled.connect(self._cancel_update)
        self._progress_dialog.show()

        self._downloader = UpdateDownloader(url, self)
        self._downloader.progress.connect(self._on_update_progress)
        self._downloader.finished_ok.connect(self._on_update_downloaded)
        self._downloader.error_occurred.connect(self._on_update_error)
        self._downloader.start()

    def _cancel_update(self):
        self._update_cancelled = True
        if self._downloader and self._downloader.isRunning():
            self._downloader.cancel()
            self._downloader.wait(2000)
        if self._progress_dialog:
            self._progress_dialog.close()
            self._progress_dialog = None

    def _on_update_progress(self, p):
        if self._progress_dialog:
            self._progress_dialog.setValue(p)

    def _on_update_downloaded(self, new_dir):
        if self._progress_dialog:
            self._progress_dialog.setValue(100)
            self._progress_dialog.close()
            self._progress_dialog = None

        logger.info("更新已下载完成：%s", new_dir)
        reply = QMessageBox.question(
            self, "更新就绪",
            "更新已下载并解压完成。\n点击“是”将立即关闭程序并完成更新（随后自动重启）。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if reply != QMessageBox.Yes:
            return

        if not launch_updater(new_dir):
            QMessageBox.warning(self, "提示", "无法启动更新程序，请手动覆盖更新。")
            return

        self._shutting_down = True
        QApplication.quit()

    def _on_update_error(self, err):
        if self._progress_dialog:
            self._progress_dialog.close()
            self._progress_dialog = None
        if self._update_cancelled:
            self._update_cancelled = False
            return
        logger.error("下载或解压更新失败：%s", err)
        QMessageBox.critical(self, "更新失败", f"下载或解压更新失败：\n{err}")

    # ---------- 名单 / 分组 ----------
    def _collect_groups(self) -> List[str]:
        seen: List[str] = []
        for r in self.records:
            if r["group"] not in seen:
                seen.append(r["group"])
        return seen if seen else [DEFAULT_GROUP]

    def add_record(self, name: str, group: str = DEFAULT_GROUP, weight: float = DEFAULT_WEIGHT) -> bool:
        name = (name or "").strip()
        if not name:
            return False
        for r in self.records:
            if r["name"] == name:
                return False
        group = (group or "").strip() or DEFAULT_GROUP
        self.records.append({"name": name, "group": group, "weight": float(weight)})
        return True

    def save_data(self) -> bool:
        try:
            history = {
                name: int(count)
                for name, count in self.history_counts.items()
                if int(count) > 0
            }
            data = {
                "groups": self._collect_groups(),
                "records": self.records,
                "history_counts": history,
            }
            with open(self.data_path, "w", encoding="utf-8") as f:
                import json
                json.dump(data, f, ensure_ascii=False, indent=2)
            return True
        except Exception:
            logger.exception("保存名单数据失败")
            return False

    def load_data(self):
        self.history_counts = {}
        if not os.path.exists(self.data_path):
            return
        try:
            import json
            with open(self.data_path, encoding="utf-8") as f:
                data = json.load(f)
            self.records = []
            for r in data.get("records", []):
                name = str(r.get("name", "")).strip()
                if not name:
                    continue
                self.records.append({
                    "name": name,
                    "group": str(r.get("group", DEFAULT_GROUP)).strip() or DEFAULT_GROUP,
                    "weight": float(r.get("weight", DEFAULT_WEIGHT)),
                })

            raw_history = data.get("history_counts", {})
            if isinstance(raw_history, dict):
                for name, count in raw_history.items():
                    name = str(name).strip()
                    if not name:
                        continue
                    try:
                        value = int(count)
                    except (TypeError, ValueError):
                        continue
                    if value > 0:
                        self.history_counts[name] = value
        except Exception:
            logger.exception("加载名单数据失败")

        logger.debug("已加载 %d 条名单记录", len(self.records))

    def record_draw(self, names):
        """记录一次抽取，供 SecRandom 等基于历史次数的插件计算权重。"""
        changed = False
        for name in names or []:
            name = str(name or "").strip()
            if not name:
                continue
            self.history_counts[name] = self.history_counts.get(name, 0) + 1
            changed = True
        if changed:
            self.save_data()

    def reset_draw_history(self):
        """清空所有姓名的累计抽取次数（不影响名单与权重）。"""
        self.history_counts.clear()
        self.save_data()
        logger.info("已清空抽取历史")

    def _refresh_all(self):
        self._refresh_groups()
        self._refresh_status()

    def _refresh_groups(self):
        groups = self._collect_groups()
        cur_single = self.single_combo.currentText()
        self.single_combo.blockSignals(True)
        self.single_combo.clear()
        self.single_combo.addItems(groups)
        idx = self.single_combo.findText(cur_single)
        if idx >= 0:
            self.single_combo.setCurrentIndex(idx)
        self.single_combo.blockSignals(False)

        checked = set()
        for i in range(self.multi_list.count()):
            it = self.multi_list.item(i)
            if it.checkState() == Qt.Checked:
                checked.add(it.text())
        self.multi_list.clear()
        for g in groups:
            item = QListWidgetItem(g)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if g in checked else Qt.Unchecked)
            self.multi_list.addItem(item)

    def _refresh_status(self):
        groups = self._collect_groups()
        if self.records:
            text = f"共 {len(self.records)} 人 | {len(groups)} 个分组"
        else:
            text = "尚未导入名单"
        plugin_text = self.plugin_manager.status_text()
        if plugin_text:
            text += f" | {plugin_text}"
        self.status_label.setText(text)

    # ---------- 抽取 ----------
    def quick_pick(self, k: int = 1):
        if not self.records:
            return None, None
        pool = [(r["name"], max(0.0, float(r["weight"]))) for r in self.records]
        available = [p for p in pool if p[1] > 0]
        if not available:
            return None, None
        k = max(1, min(int(k), len(available)))
        allowed = {n for n, _ in available}
        plugin_candidates = [dict(r) for r in self.records if r["name"] in allowed]

        names, plugin_name = self._pick_with_plugins(plugin_candidates, k, "all", [])
        if names is None:
            names = weighted_sample(pool, k)
            plugin_name = None
        self.record_draw(names)
        logger.debug("快捷抽取：k=%d 结果=%d 插件=%s",
                     k, len(names or []), plugin_name or "无")
        return names, plugin_name

    def draw(self):
        if self._anim_timer.isActive():
            # 动画进行中的重复触发（快捷键 / 连点）直接忽略，避免状态错乱
            return
        if not self.records:
            QMessageBox.warning(self, "提示", "名单为空，请先点“名单管理”导入或添加。")
            return

        mode = self.mode_combo.currentData()
        scope_groups: List[str] = []

        if mode == "all":
            candidates = list(self.records)
        elif mode == "single":
            g = self.single_combo.currentText()
            scope_groups = [g]
            candidates = [r for r in self.records if r["group"] == g]
            if not candidates:
                QMessageBox.warning(self, "提示", f"分组[{g}]没有成员。")
                return
        else:
            selected = [
                self.multi_list.item(i).text()
                for i in range(self.multi_list.count())
                if self.multi_list.item(i).checkState() == Qt.Checked
            ]
            if not selected:
                QMessageBox.warning(self, "提示", "请至少勾选一个分组。")
                return
            scope_groups = list(selected)
            candidates = [r for r in self.records if r["group"] in selected]
            if not candidates:
                QMessageBox.warning(self, "提示", "所选分组没有成员。")
                return

        pool = [(r["name"], max(0.0, float(r["weight"]))) for r in candidates]
        available = [p for p in pool if p[1] > 0]
        if not available:
            QMessageBox.warning(self, "提示", "当前候选人的权重都为 0。")
            return

        k = self.count_spin.value()
        if k > len(available):
            QMessageBox.warning(self, "提示", f"候选人数只有 {len(available)} 人，请调整抽取人数。")
            return

        allowed = {n for n, _ in available}
        plugin_candidates = [dict(r) for r in candidates if r["name"] in allowed]
        result, used_plugin = self._pick_with_plugins(plugin_candidates, k, mode, scope_groups)

        if result is None:
            result = weighted_sample(pool, k)
            used_plugin = None

        self.record_draw(result)
        self._last_plugin = used_plugin
        logger.info(
            "抽取完成：mode=%s groups=%s 候选=%d 结果=%d 插件=%s",
            mode, scope_groups, len(available), len(result),
            used_plugin or "无",
        )
        if self._draw_animation_enabled():
            self._start_animation(result)
        else:
            # “开启动画”关闭时直接展示结果；桌宠快捷抽取始终不经过这里
            self._apply_draw_result(result)

    def _pick_with_plugins(self, plugin_candidates, k, mode, scope_groups):
        if not plugin_candidates:
            return None, None
        try:
            self.plugin_manager.reload_if_changed()
        except Exception:
            pass

        if not self.plugin_manager.plugins:
            return None, None

        context = {
            "mode": mode,
            "mode_text": {"all": "全局抽取", "single": "组内抽取", "multi": "多组抽取"}.get(mode, str(mode)),
            "groups": list(scope_groups),
            "count": k,
            "total_records": len(self.records),
            "candidate_count": len(plugin_candidates),
            "version": CURRENT_VERSION,
            # SecRandom 等插件用累计抽取次数计算动态权重；
            # 没有历史时插件会自行回退到候选人自带的 weight。
            "history_counts": dict(self.history_counts),
            "history_total": sum(self.history_counts.values()),
            "say": self._pet_say if self._pet else lambda text, duration=5: None,
            "hide_ui": self._pet.hide_all_ui if self._pet else lambda: None,
        }

        try:
            plugin_name, names = self.plugin_manager.try_pick(plugin_candidates, k, context)
        except Exception:
            return None, None

        if not names:
            return None, None
        return names, plugin_name

    # ---------- 结果区 ----------
    def _display_font(self, size: int) -> QFont:
        font = QFont(self.display.font())
        font.setPixelSize(max(1, int(size)))
        font.setBold(True)
        return font

    def _fit_display_font(self, line_count: int, longest: str) -> int:
        """二分查找能把所有行都放下的最大字号。"""
        viewport = self.display.viewport().size()
        max_w = max(24, viewport.width() - 12)   # 留出 padding / 滚动条余量
        max_h = max(24, viewport.height() - 10)
        line_count = max(1, int(line_count))
        low, high = self._display_min_font, self._display_max_font
        best = self._display_min_font
        while low <= high:
            mid = (low + high) // 2
            metrics = QFontMetrics(self._display_font(mid))
            if (
                metrics.lineSpacing() * line_count <= max_h
                and metrics.horizontalAdvance(longest or "") <= max_w
            ):
                best = mid
                low = mid + 1
            else:
                high = mid - 1
        return best

    @staticmethod
    def _preferred_display_font(line_count: int) -> int:
        """沿用人数的“期望字号”设计值，只在放不下时才缩小。"""
        if line_count <= 1:
            return 72
        if line_count <= 3:
            return 48
        if line_count <= 8:
            return 36
        return 28

    def _apply_display_style(self, text: str):
        """按当前结果自适应字号，保证抽到的人能一次看全。

        字号不再写死成 72/48/36/28：结果多、窗口小时自动缩小，
        缩到最小字号仍然放不下（例如一次抽几十人）才保留滚动条。
        """
        lines = (text or "").split("\n")
        longest = max(lines, key=len) if lines else ""
        size = min(
            self._preferred_display_font(len(lines)),
            self._fit_display_font(len(lines), longest),
        )
        self.display.setFont(self._display_font(size))

        # QTextDocument 的真实排版高度和 QFontMetrics 估算可能差一两像素，再兜一层
        viewport_h = max(24, self.display.viewport().height() - 8)
        document = self.display.document()
        document.setTextWidth(max(24, self.display.viewport().width()))
        while size > self._display_min_font and document.size().height() > viewport_h:
            size -= 1
            self.display.setFont(self._display_font(size))

    def _scroll_display_to_top(self):
        """把结果区滚回顶部，避免只看到结果的后半截。"""
        try:
            cursor = self.display.textCursor()
            cursor.movePosition(QTextCursor.Start)
            self.display.setTextCursor(cursor)
            scrollbar = self.display.verticalScrollBar()
            if scrollbar is not None:
                scrollbar.setValue(0)
        except Exception:
            pass

    def _set_display_text(self, text: str):
        self.display.setText(text)
        self.display.selectAll()
        self.display.setAlignment(Qt.AlignCenter)
        cursor = self.display.textCursor()
        cursor.clearSelection()
        self.display.setTextCursor(cursor)
        self._apply_display_style(text)
        self._scroll_display_to_top()

    # ---------- 抽取动画 ----------
    def _draw_animation_enabled(self) -> bool:
        """主窗口抽取是否播放动画；每次抽取都重新读取，设置修改后立即生效。"""
        try:
            return bool(load_dismiss_config().get(
                "draw_animation_enabled", DEFAULT_DRAW_ANIMATION_ENABLED,
            ))
        except Exception:
            logger.exception("读取“开启动画”设置失败，按默认开启处理")
            return DEFAULT_DRAW_ANIMATION_ENABLED

    def _dispose_card_overlay(self):
        overlay = getattr(self, "_card_overlay", None)
        self._card_overlay = None
        if overlay is not None:
            try:
                overlay.hide()
                overlay.deleteLater()
            except RuntimeError:
                pass

    def _start_animation(self, final_result: List[str]):
        self._anim_final = list(final_result)
        self._anim_ticks = 0
        self.display.clear()
        self._apply_display_style("\n".join(final_result))

        self._dispose_card_overlay()
        overlay = CardDrawAnimation(self.display.viewport(), final_result)
        self._card_overlay = overlay
        overlay.start()
        overlay.update()

        self.draw_btn.setEnabled(False)
        self.draw_btn.setText("抽取中…")
        self._anim_timer.start()
        # 动画理论时长之外再多给 1 秒余量，应对界面卡顿后强制收尾
        self._anim_watchdog.start(int(DRAW_ANIMATION_DURATION * 1000) + 1000)

    def _anim_tick(self):
        self._anim_ticks += 1
        overlay = self._card_overlay
        if overlay is None:
            self._finish_animation()
            return
        overlay.update()
        if overlay.is_finished():
            self._finish_animation()

    def _apply_draw_result(self, final_result: List[str]):
        """把正式结果写进结果区并更新标题（有动画 / 无动画共用）。"""
        self._set_display_text("\n".join(final_result))
        title = self._base_title or "随机点名器"
        if self._last_plugin:
            title = f"{title} — 插件：{self._last_plugin}"
        self.setWindowTitle(title)

    def _finish_animation(self):
        """结束动画并恢复按钮；无论显示环节是否出错都不能把界面卡在“抽取中…”。"""
        self._anim_watchdog.stop()
        self._anim_timer.stop()
        self._dispose_card_overlay()
        try:
            self._apply_draw_result(self._anim_final)
        finally:
            self.draw_btn.setEnabled(True)
            self.draw_btn.setText("开始抽取")

    def _force_finish_animation(self):
        """兜底：动画定时器没能正常收尾时强制恢复界面。"""
        if not self._anim_timer.isActive() and self.draw_btn.isEnabled():
            return
        logger.warning(
            "抽取动画未能正常结束（ticks=%s），已强制恢复界面", self._anim_ticks,
        )
        self._finish_animation()

    def closeEvent(self, event):
        # 动画还没播完就关窗口（点 X / Alt+F4）时，_cleanup_threads 会停掉动画定时器，
        # 以前按钮就永远停在“抽取中…”：关掉窗口、再从桌宠打开，既没法再抽、
        # 结果区又是动画的半截随机名字。这里先把结果落地并恢复按钮，再做清理。
        if self._anim_timer.isActive():
            self._finish_animation()
        self._cleanup_threads()
        super().closeEvent(event)

    def open_admin_window(self):
        dlg = AdminWindow(self, self)
        dlg.exec_()
        self._refresh_all()

    def open_plugin_window(self):
        from .widgets.plugin_window import PluginWindow
        dlg = PluginWindow(self, self)
        dlg.exec_()
        try:
            self.plugin_manager.reload_if_changed()
        except Exception:
            pass
        self._refresh_status()

    def _auto_load(self):
        self.load_data()
        self._refresh_all()
