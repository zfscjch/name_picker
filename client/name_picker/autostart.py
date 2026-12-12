# -*- coding: utf-8 -*-
"""Windows 开机自启。

按以下顺序尝试，任意一种成功即返回：
  1. HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run（最小权限 KEY_SET_VALUE）；
     写入后清除任务管理器里遗留的“已禁用”标记（StartupApproved），
     否则注册表值虽然存在，开机也不会启动；
  2. “启动”文件夹里的 NamePickerPet.lnk（用 PowerShell 创建）；
  3. “启动”文件夹里的 NamePickerPet.bat（纯文本写入，不依赖脚本宿主）；
  4. “启动”文件夹里的 NamePickerPet.vbs（WScript 隐藏窗口启动）。

打包后的 exe 往往没有数字签名、公司名，安全软件会把“未知程序修改开机启动项”
当成可疑行为直接拦截（源码运行时 python.exe 已被信任，所以不会触发），
因此这里逐级回退；全部失败时通过 last_error() 返回每一步的具体原因，
并可用 open_startup_folder() 引导用户手动添加。
"""
import json
import logging
import os
import subprocess
import sys

from .config import AUTOSTART_KEY, BASE_DIR, get_entry_script

logger = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APPROVED_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion"
    r"\Explorer\StartupApproved\Run"
)
SHORTCUT_NAME = "NamePickerPet.lnk"
BAT_NAME = "NamePickerPet.bat"
VBS_NAME = "NamePickerPet.vbs"
STATE_NAME = "autostart_state.json"

# CSIDL_STARTUP：当前用户的“启动”文件夹
CSIDL_STARTUP = 0x0007

_last_error = ""


def last_error() -> str:
    """最近一次设置自启失败的原因（成功时为空串）。"""
    return _last_error


def _set_error(message: str):
    global _last_error
    _last_error = message or ""
    if message:
        logger.warning("开机自启：%s", message)


# ---------- 启动命令 / 路径 ----------
def _launch_targets():
    """返回 (target, arguments, working_dir, icon_path)。"""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        return exe, "", os.path.dirname(exe), exe
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    script = get_entry_script()
    return pyw, f'"{script}"', os.path.dirname(script) or os.getcwd(), pyw


def _app_command() -> str:
    """注册表 Run 值里的启动命令（带双引号）。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    return f'"{pyw}" "{get_entry_script()}"'


def _startup_dir() -> str:
    """返回当前用户“启动”文件夹。

    优先用 Windows 的 Known Folder API：APPDATA 环境变量在部分打包 / 受限
    环境下可能不准确，直接拿系统路径更可靠。
    """
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        # SHGetFolderPathW(HWND, CSIDL, HANDLE, DWORD, LPWSTR)
        if ctypes.windll.shell32.SHGetFolderPathW(
            None, CSIDL_STARTUP, None, 0, buf
        ) == 0 and buf.value:
            return buf.value
    except Exception:
        pass

    appdata = os.environ.get("APPDATA")
    if not appdata:
        return ""
    return os.path.join(
        appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup"
    )


def _shortcut_path() -> str:
    startup = _startup_dir()
    return os.path.join(startup, SHORTCUT_NAME) if startup else ""


def _bat_path() -> str:
    startup = _startup_dir()
    return os.path.join(startup, BAT_NAME) if startup else ""


def _vbs_path() -> str:
    startup = _startup_dir()
    return os.path.join(startup, VBS_NAME) if startup else ""


def _state_path() -> str:
    return os.path.join(BASE_DIR, STATE_NAME)


def _ps_quote(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _vbs_escape(text: str) -> str:
    return str(text).replace('"', '""')


def _is_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# ---------- 注册表 ----------
def _write_run_value() -> bool:
    try:
        import winreg
    except ImportError:
        _set_error("当前环境没有 winreg，无法写入注册表")
        return False

    key = None
    try:
        # 最小权限：只申请写入权限，避免 KEY_ALL_ACCESS 在受限环境下失败
        key = winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        )
        winreg.SetValueEx(key, AUTOSTART_KEY, 0, winreg.REG_SZ, _app_command())
        return True
    except OSError as e:
        _set_error(f"写入注册表 Run 失败（{e}）")
        return False
    finally:
        if key is not None:
            try:
                winreg.CloseKey(key)
            except OSError:
                pass


def _delete_run_value() -> bool:
    try:
        import winreg
    except ImportError:
        return False

    key = None
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        )
    except FileNotFoundError:
        return True      # Run 键不存在，视为已清理
    except OSError as e:
        _set_error(f"打开注册表 Run 失败（{e}）")
        return False

    try:
        winreg.DeleteValue(key, AUTOSTART_KEY)
        return True
    except FileNotFoundError:
        return True
    except OSError as e:
        _set_error(f"删除注册表 Run 项失败（{e}）")
        return False
    finally:
        try:
            winreg.CloseKey(key)
        except OSError:
            pass


def _clear_startup_approved():
    """清除任务管理器里“启动应用已禁用”的标记。

    Windows 会在 StartupApproved\\Run 下记录同名二进制值；值为禁用状态时，
    即使 Run 里还有启动命令也不会随开机运行。删除该值即可恢复默认启用。
    """
    try:
        import winreg
    except ImportError:
        return
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, STARTUP_APPROVED_KEY, 0, winreg.KEY_SET_VALUE
        )
    except OSError:
        return
    try:
        winreg.DeleteValue(key, AUTOSTART_KEY)
    except OSError:
        pass
    finally:
        try:
            winreg.CloseKey(key)
        except OSError:
            pass


# ---------- 启动文件夹：快捷方式 ----------
def _create_shortcut() -> bool:
    lnk = _shortcut_path()
    if not lnk:
        _set_error("找不到启动文件夹")
        return False
    try:
        os.makedirs(os.path.dirname(lnk), exist_ok=True)
    except OSError as e:
        _set_error(f"创建启动文件夹失败（{e}）")
        return False

    target, arguments, workdir, icon = _launch_targets()
    script = (
        "$ErrorActionPreference = 'Stop'\n"
        "$ws = New-Object -ComObject WScript.Shell\n"
        f"$sc = $ws.CreateShortcut({_ps_quote(lnk)})\n"
        f"$sc.TargetPath = {_ps_quote(target)}\n"
        f"$sc.Arguments = {_ps_quote(arguments)}\n"
        f"$sc.WorkingDirectory = {_ps_quote(workdir)}\n"
        f"$sc.IconLocation = {_ps_quote(icon + ',0')}\n"
        "$sc.Save()\n"
    )

    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-Command", script,
            ],
            creationflags=creationflags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except Exception as e:
        _set_error(f"调用 PowerShell 创建快捷方式失败（{e}）")
        return False

    if not os.path.exists(lnk):
        _set_error("快捷方式未生成（PowerShell 可能被安全软件拦截）")
        return False
    return True


# ---------- 启动文件夹：批处理（纯文本，最不容易被拦） ----------
def _create_bat() -> bool:
    path = _bat_path()
    if not path:
        _set_error("找不到启动文件夹")
        return False

    target, arguments, _workdir, _icon = _launch_targets()
    command = f'"{target}"'
    if arguments:
        command += " " + arguments

    content = (
        "@echo off\r\n"
        f'start "" {command}\r\n'
    )

    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # cmd.exe 按系统 ANSI 代码页读取批处理；中文用户名时用 mbcs 才不会乱码
        encoding = "mbcs" if os.name == "nt" else "utf-8"
        with open(path, "w", encoding=encoding, newline="") as f:
            f.write(content)
        return True
    except (OSError, UnicodeError) as e:
        _set_error(f"创建启动批处理失败（{e}）")
        return False


# ---------- 启动文件夹：VBS ----------
def _create_vbs() -> bool:
    path = _vbs_path()
    if not path:
        _set_error("找不到启动文件夹")
        return False

    target, arguments, workdir, _icon = _launch_targets()
    command = f'"{target}"'
    if arguments:
        command += " " + arguments

    content = (
        'Set sh = CreateObject("WScript.Shell")\r\n'
        f'sh.CurrentDirectory = "{_vbs_escape(workdir)}"\r\n'
        f'sh.Run "{_vbs_escape(command)}", 0, False\r\n'
    )

    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # WSH 需要 UTF-16 LE（带 BOM）才能正确解析含中文的路径。
        # newline="" 保持内容里已有的 \r\n，否则会被再转义成 \r\r\n。
        with open(path, "w", encoding="utf-16", newline="") as f:
            f.write(content)
        return True
    except OSError as e:
        _set_error(f"创建启动脚本失败（{e}）")
        return False


def _remove_startup_entries() -> bool:
    removed = False
    for path in (_shortcut_path(), _bat_path(), _vbs_path()):
        if not path or not os.path.exists(path):
            continue
        try:
            os.remove(path)
            removed = True
        except OSError as e:
            _set_error(f"删除启动项失败（{e}）")
    return removed


# ---------- 对外接口 ----------
def set_autostart(enable: bool) -> bool:
    global _last_error
    if os.name != "nt":
        return False
    _last_error = ""

    if enable:
        errors = []

        if _write_run_value():
            _clear_startup_approved()
            # 注册表已生效：清掉以前的兜底启动项，避免开机启动两次
            _remove_startup_entries()
            return True
        errors.append(_last_error or "写入注册表 Run 失败")

        if _create_shortcut():
            return True
        errors.append(_last_error or "创建启动快捷方式失败")

        if _create_bat():
            return True
        errors.append(_last_error or "创建启动批处理失败")

        if _create_vbs():
            return True
        errors.append(_last_error or "创建启动脚本失败")

        hint = "" if _is_admin() else "（当前未以管理员身份运行）"
        _last_error = "；".join(errors) + hint
        logger.error("开机自启全部方式失败：%s", _last_error)
        return False

    ok = _delete_run_value()
    ok = _remove_startup_entries() or ok
    return ok


def is_autostart_enabled() -> bool:
    if os.name != "nt":
        return False

    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ
        )
    except OSError:
        key = None

    if key is not None:
        try:
            winreg.QueryValueEx(key, AUTOSTART_KEY)
            return True
        except OSError:
            pass
        finally:
            try:
                winreg.CloseKey(key)
            except OSError:
                pass

    paths = [_shortcut_path(), _bat_path(), _vbs_path()]
    return any(p and os.path.exists(p) for p in paths)


def open_startup_folder() -> bool:
    """在资源管理器里打开“启动”文件夹（用于手动添加快捷方式）。"""
    path = _startup_dir()
    if not path or not os.path.isdir(path):
        return False
    try:
        os.startfile(path)
        return True
    except Exception:
        try:
            subprocess.Popen(["explorer.exe", path])
            return True
        except Exception:
            return False


def ensure_autostart() -> None:
    """首次运行默认开启自启；之后尊重用户在右键菜单里的开关。

    用一个持久标记文件区分“从未初始化”和“用户主动关闭”，
    避免每次启动都强行把用户关掉的自启重新打开。

    启动阶段只走注册表（毫秒级）：如果注册表被拦截，就静默跳过，
    不在这里调用 PowerShell / 写启动文件夹，以免拖慢程序启动；
    用户在右键菜单里手动开启时会走完整的多级回退。
    """
    if os.name != "nt":
        return
    state = _state_path()
    if os.path.exists(state):
        return
    if not _write_run_value():
        return
    _clear_startup_approved()
    _remove_startup_entries()
    try:
        os.makedirs(os.path.dirname(state), exist_ok=True)
        with open(state, "w", encoding="utf-8") as f:
            json.dump({"initialized": True}, f)
    except OSError:
        pass
