# -*- coding: utf-8 -*-
"""统一日志配置。

- 默认写入 ``<程序目录>/logs/name_picker.log``，按 2 MB 轮转、保留 5 份；
- 程序目录不可写（例如装在 Program Files）时，自动退回
  ``%LOCALAPPDATA%/NamePickerPet/logs``；
- 有可用的 stderr（源码运行 / 控制台）时同时输出到控制台；
- 安装 ``sys.excepthook`` / ``threading.excepthook``，未捕获异常会带堆栈写进日志；
- 接管 Qt 的 warning 及以上消息（``qInstallMessageHandler``）；
- 启用 ``faulthandler``，硬崩溃（段错误等）追加到 ``logs/crash.log``。

环境变量（可选）：

    NAME_PICKER_LOG_DIR     自定义日志目录
    NAME_PICKER_LOG_LEVEL   DEBUG / INFO / WARNING / ERROR / CRITICAL（默认 INFO）
"""
import faulthandler
import logging
import logging.handlers
import os
import sys
import threading
import time

from .config import BASE_DIR, CURRENT_VERSION

LOG_FILE_NAME = "name_picker.log"
CRASH_FILE_NAME = "crash.log"
MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 5

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_configured = False
_log_dir = None
_log_path = None
_crash_stream = None
_qt_handler = None


# ---------- 日志目录 ----------
def _candidate_dirs():
    override = os.environ.get("NAME_PICKER_LOG_DIR", "").strip()
    if override:
        return [os.path.abspath(os.path.expanduser(override))]

    dirs = [os.path.join(BASE_DIR, "logs")]
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        dirs.append(os.path.join(local, "NamePickerPet", "logs"))
    dirs.append(os.path.join(os.path.expanduser("~"), ".name_picker", "logs"))
    return dirs


def _is_writable_dir(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, f".write_test_{os.getpid()}")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def resolve_log_dir() -> str:
    """返回可写的日志目录；都不可写时返回最后候选（写入时再报错）。"""
    global _log_dir
    if _log_dir is not None:
        return _log_dir
    candidates = _candidate_dirs()
    for path in candidates:
        if _is_writable_dir(path):
            _log_dir = path
            break
    else:
        _log_dir = candidates[-1]
    return _log_dir


def log_file_path() -> str:
    """当前日志文件的完整路径。"""
    global _log_path
    if _log_path is None:
        _log_path = os.path.join(resolve_log_dir(), LOG_FILE_NAME)
    return _log_path


# ---------- 初始化 ----------
def _level_from_env() -> int:
    raw = os.environ.get("NAME_PICKER_LOG_LEVEL", "").strip().upper()
    if not raw:
        return logging.INFO
    value = getattr(logging, raw, None)
    if isinstance(value, int):
        return value
    try:
        return int(raw)
    except ValueError:
        return logging.INFO


def setup_logging(level=None, console=None) -> str:
    """初始化根 logger，返回日志文件路径。重复调用无副作用。"""
    global _configured
    path = log_file_path()
    if _configured:
        return path
    _configured = True

    if level is None:
        level = _level_from_env()
    if console is None:
        console = sys.stderr is not None

    root = logging.getLogger()
    root.setLevel(level)
    # 本函数在程序启动最早期调用，清掉可能存在的默认 handler，保证格式统一
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = logging.Formatter(LOG_FORMAT, DATE_FORMAT)

    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            path,
            maxBytes=MAX_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
            delay=True,          # 没有日志时不创建空文件
        )
        file_handler.setFormatter(formatter)
        file_handler.setLevel(level)
        root.addHandler(file_handler)
    except OSError:
        pass

    if console:
        try:
            stream_handler = logging.StreamHandler()
            stream_handler.setFormatter(formatter)
            stream_handler.setLevel(level)
            root.addHandler(stream_handler)
        except Exception:
            pass

    if not root.handlers:
        # 文件和控制台都不可用：至少让默认的 lastResort 输出一条提示
        logging.getLogger("name_picker").error("日志初始化失败：%s", path)

    _install_excepthooks()
    _install_qt_message_handler()
    _enable_faulthandler()
    return path


def log_startup_info():
    """记录启动环境，方便从日志里还原用户现场。"""
    logger = logging.getLogger("name_picker")
    logger.info("=" * 64)
    logger.info("随机点名器启动：v%s", CURRENT_VERSION)
    logger.info(
        "Python %s | %s | frozen=%s",
        sys.version.split()[0], sys.platform, bool(getattr(sys, "frozen", False)),
    )
    logger.info("可执行文件：%s", sys.executable)
    logger.info("日志文件：%s", log_file_path())
    logger.info("=" * 64)


# ---------- 未捕获异常 ----------
def _handle_exception(exc_type, exc_value, exc_tb):
    if issubclass(exc_type, KeyboardInterrupt):
        return
    logging.getLogger("name_picker").critical(
        "未捕获异常", exc_info=(exc_type, exc_value, exc_tb),
    )


def _handle_thread_exception(args):
    if args.exc_type in (SystemExit, KeyboardInterrupt):
        return
    name = args.thread.name if args.thread is not None else "unknown"
    logging.getLogger("name_picker").critical(
        "线程 %s 未捕获异常", name,
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )


def _install_excepthooks():
    sys.excepthook = _handle_exception
    if hasattr(threading, "excepthook"):
        threading.excepthook = _handle_thread_exception


# ---------- Qt 消息 ----------
def _install_qt_message_handler():
    global _qt_handler
    if _qt_handler is not None:
        return
    try:
        from PyQt5.QtCore import QtMsgType, qInstallMessageHandler
    except Exception:
        return

    levels = {
        QtMsgType.QtDebugMsg: logging.DEBUG,
        QtMsgType.QtInfoMsg: logging.INFO,
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }
    logger = logging.getLogger("qt")

    def handler(mode, context, message):
        level = levels.get(mode, logging.INFO)
        if level < logging.WARNING:
            return
        logger.log(level, "%s", message)
        # Qt 原本会输出到调试器 / 控制台，这里保留一份，避免丢失现场
        if sys.stderr is not None:
            try:
                sys.stderr.write(message + "\n")
                sys.stderr.flush()
            except Exception:
                pass

    _qt_handler = handler
    qInstallMessageHandler(handler)


# ---------- 硬崩溃 ----------
def _enable_faulthandler():
    global _crash_stream
    if _crash_stream is not None:
        return
    try:
        crash_path = os.path.join(os.path.dirname(log_file_path()), CRASH_FILE_NAME)
        stream = open(crash_path, "a", encoding="utf-8")
        stream.write(f"\n===== {time.strftime(DATE_FORMAT)} 启动 =====\n")
        stream.flush()
        faulthandler.enable(file=stream, all_threads=True)
        _crash_stream = stream
    except Exception:
        _crash_stream = None
