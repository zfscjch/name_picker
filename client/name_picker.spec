# -*- mode: python ; coding: utf-8 -*-
"""随机点名器打包配置（PyInstaller onedir 模式）。

打包命令（在 client 目录执行）：
    pyinstaller name_picker.spec --noconfirm

打包后的资源布局（PyInstaller 6 默认 contents_directory 为 ``_internal``）：
    dist/name_picker/_internal/
        main_window.ui / admin_window.ui / ...   # 各窗口 UI
        pet_icon.png / pet_icon.ico / pet.ico    # 图标
        pets/pet_actions.json                    # 桌宠外观索引
        pets/pet_actions_*.webp                  # 桌宠动作表

运行时通过 ``config.ui_path()`` 从 ``sys._MEIPASS`` 读取上述资源。因此所有
``pets/`` 下的文件必须以 ``pets/`` 为目标目录整体打包，不能散落到根目录，也
不能遗漏 ``pet_actions.json`` 引用的动作表。
"""
import json
import os
import sys

from PyInstaller.utils.hooks import collect_submodules


APP_NAME = "name_picker"
PROJECT_ROOT = os.path.abspath(SPECPATH)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

ENTRY_SCRIPT = os.path.join(PROJECT_ROOT, "name_picker.py")
BUNDLE_ROOT = "."          # 对应 sys._MEIPASS 根目录（_internal/）
PETS_DIRNAME = "pets"      # 必须与 pet_appearance.PET_ASSET_DIR 保持一致

# 运行时必需且位于 client 根目录的资源（目标目录均为 _internal/）
REQUIRED_RUNTIME_FILES = (
    "main_window.ui",
    "admin_window.ui",
    "weight_dialog.ui",
    "settings_dialog.ui",
    "plugin_window.ui",
    "pet_icon.png",
)

# 存在则一并打包：备用图标与桌宠素材的署名文件
OPTIONAL_RUNTIME_FILES = (
    "pet_icon.ico",
    "pet.ico",
    "NOTICE-llm-pet.md",
)

# 确认运行时不需要的模块，减少打包体积与无关依赖
EXCLUDED_MODULE_NAMES = (
    # 构建工具、测试与语法高亮
    "pygments", "Cython", "cython", "pyximport", "wheel", "distutils",
    # HTML / XML 解析相关的可选依赖
    "html5lib", "bs4", "BeautifulSoup", "soupsieve", "webencodings",
    "cssselect", "lxml_html_clean", "lxml",
    # openpyxl 仅在嵌入图片时用到 PIL；本程序只读取名单
    "PIL", "numpy",
    # 本程序不使用的库
    "yaml", "psutil", "pygame",
    # Python 2 遗留名 / 不存在的模块（排除无害）
    "_winreg", "xmlrpclib", "urllib2", "urlparse", "htmlentitydefs",
    "cgi", "dl", "vms_lib", "java", "ctags", "StringIO",
    "_dummy_thread", "_manylinux", "_typeshed",
    # 其他未使用的可选依赖
    "jaraco", "more_itertools", "backports", "tomli", "zipp",
    "trove_classifiers", "threadpoolctl", "pythran", "cchardet",
    "olefile", "annotationlib", "compression", "genshi",
    "sitecustomize", "usercustomize", "win32pdh",
)

# 这些模块依赖 pkg_resources / runtime hooks，不能排除：
#   _pyi_rth_utils（pyi_rth_pyqt5 依赖）、pyimod02_importers（pyi_rth_pkgutil 依赖）
# 同样不要排除 et_xmlfile、chardet、charset_normalizer、typing_extensions、
# importlib_resources、six、setuptools/pkg_resources/packaging/importlib_metadata。
#
# 以下 Qt 翻译、ANGLE、QML 等文件对纯 QWidget 程序无用，可按路径关键词过滤。
EXCLUDED_ENTRY_PATTERNS = (
    "translations",                 # Qt 翻译文件
    "opengl32sw.dll",               # 软件 OpenGL 回退
    "d3dcompiler_",                 # ANGLE 的 D3D 编译器
    "libGLESv2.dll", "libEGL.dll",  # ANGLE 动态 OpenGL
    "Qt5Qml.dll", "Qt5Quick.dll", "Qt5QmlModels.dll",
    "Qt5Network.dll", "Qt5Svg.dll", "Qt5WebSockets.dll", "Qt5DBus.dll",
    "qminimal.dll", "qoffscreen.dll", "qwebgl.dll",
    "qtuiotouchplugin.dll",
    "qxdgdesktopportal.dll",
    "widget-plugins",               # Qt Designer 插件脚本
    # 程序只用到 PNG / WebP 动作表与 ICO 图标；qwebp.dll 必须保留
    "qgif.dll", "qicns.dll", "qtga.dll", "qtiff.dll", "qwbmp.dll",
    "qjpeg.dll", "qsvg.dll", "qsvgicon.dll",
)


# ---------- 资源收集与校验 ----------
def _require_path(name):
    path = os.path.join(PROJECT_ROOT, name)
    if not os.path.exists(path):
        raise SystemExit(f"[spec] 缺少打包必需的资源: {path}")
    return path


def _require_file(name):
    path = _require_path(name)
    if not os.path.isfile(path):
        raise SystemExit(f"[spec] 资源不是文件: {path}")
    return path


def _optional_file(name):
    path = os.path.join(PROJECT_ROOT, name)
    return path if os.path.isfile(path) else None


def _validate_pet_assets():
    """在开始耗时的分析前，校验 pet_actions.json 引用的动作表都存在。"""
    manifest = _require_file(os.path.join(PETS_DIRNAME, "pet_actions.json"))
    try:
        with open(manifest, encoding="utf-8") as f:
            config = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"[spec] 无法读取桌宠配置 {manifest}: {exc}") from exc

    appearances = config.get("appearances") if isinstance(config, dict) else None
    if not isinstance(appearances, list) or not appearances:
        raise SystemExit(f"[spec] 桌宠配置缺少 appearances 列表: {manifest}")

    referenced = set()
    for appearance in appearances:
        if not isinstance(appearance, dict):
            continue
        # source 只是素材来源说明，不会在运行时读取；真正需要打包的是以下两项。
        for field in ("pet_action", "static"):
            filename = str(appearance.get(field) or "").strip()
            if filename:
                referenced.add(filename)

    missing = sorted(
        filename for filename in referenced
        if not os.path.isfile(os.path.join(PROJECT_ROOT, PETS_DIRNAME, filename))
    )
    if missing:
        raise SystemExit(
            "[spec] pet_actions.json 引用的桌宠资源不存在：\n  - "
            + "\n  - ".join(missing)
        )
    return len(appearances), len(referenced)


def collect_runtime_datas():
    """收集根目录 UI / 图标和整个 pets 目录，返回 PyInstaller 的 datas 列表。"""
    datas = [(_require_file(name), BUNDLE_ROOT) for name in REQUIRED_RUNTIME_FILES]

    for name in OPTIONAL_RUNTIME_FILES:
        path = _optional_file(name)
        if path is None:
            print(f"[spec] 可选资源不存在，已跳过: {name}")
        else:
            datas.append((path, BUNDLE_ROOT))

    pets_dir = _require_path(PETS_DIRNAME)
    if not os.path.isdir(pets_dir):
        raise SystemExit(f"[spec] 桌宠资源目录不存在: {pets_dir}")
    appearance_count, referenced_count = _validate_pet_assets()

    # 整目录复制（包括 JSON、全部动作表以及以后新增的皮肤），目标目录固定为
    # pets/，保证打包后路径为 _MEIPASS/pets/*，与 ui_path("pets", ...) 一致。
    datas.append((pets_dir, PETS_DIRNAME))
    print(
        f"[spec] 桌宠资源：{appearance_count} 套外观，"
        f"{referenced_count} 个被引用文件，整目录打入 {PETS_DIRNAME}/"
    )
    return datas


# 先校验资源，缺失时立即终止，不必等到 Analysis 结束才发现
RUNTIME_DATAS = collect_runtime_datas()

# ---------- 可执行文件与模块分析 ----------
hidden_imports = collect_submodules("name_picker") + [
    "openpyxl.cell._writer",
    "openpyxl.styles",
    "openpyxl.worksheet",
]

a = Analysis(
    [ENTRY_SCRIPT],
    pathex=[PROJECT_ROOT],
    binaries=[],
    datas=RUNTIME_DATAS,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULE_NAMES,
    noarchive=False,
    optimize=0,
)


def _is_excluded(entry):
    name = entry[0].replace("\\", "/").lower()
    return any(pattern.lower() in name for pattern in EXCLUDED_ENTRY_PATTERNS)


# 过滤 PyInstaller / Qt hooks 收集到的第三方文件；本程序资源文件不会命中上面
# 的排除关键词，因此会随 Analysis 生成的 datas 一起保留。
a.binaries = [entry for entry in a.binaries if not _is_excluded(entry)]
a.datas = [entry for entry in a.datas if not _is_excluded(entry)]

pyz = PYZ(a.pure)

# exe 图标：优先 pet_icon.ico，其次 pet.ico；都不存在时使用 PyInstaller 默认图标
ICON_FILE = _optional_file("pet_icon.ico") or _optional_file("pet.ico")
# versionfile.txt 由 create_versionfile.py 生成；独立执行 spec 时允许缺失
VERSION_FILE = _optional_file("versionfile.txt")

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # 关闭 UPX：加壳后的 exe 容易被安全软件误判，进而拦截开机自启等操作
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=VERSION_FILE,
    icon=[ICON_FILE] if ICON_FILE else None,
    contents_directory="_internal",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_NAME,
)
