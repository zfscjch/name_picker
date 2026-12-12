# Name Picker 🎲

> 一个带有宠物动画和插件系统的随机点名器桌面应用。

Name Picker 是一款用 Python 编写的轻量级桌面工具，专为课堂互动、抽奖、团队任务分配等场景设计。它不仅能快速随机抽取名字，还内置了可自定义的宠物动画和插件机制，让点名过程更有趣。

---

## ✨ 功能特性

- **随机点名** — 一键从名单中随机抽取，公平公正。
- **宠物动画** — 8 帧宠物行走动画（`pet_walk_*.png`），合成为带 60fps 交叉补间的 `pet_walk.svg`，走动更连贯。
- **宠物互动** — 左键抽名、中键摸头；右键可喂小鱼干、敲小鼓、切换「自由散步 / 跟着鼠标 / 原地待机」。宠物空闲时会看向鼠标、悬停会招手打招呼、偶尔自言自语，闲着发呆还会打瞌睡，也能让它坐下来陪你学习；防拖堂全屏页里也有一条睡觉的大肥鱼。默认开启「🌙 安静模式」：走得更慢、待机动作更缓、更少说话，右键可切回活泼模式。
- **插件系统** — 通过 `plugins.py` 支持功能扩展；内置插件管理界面（`plugin_window.ui` + `plugin_window.py`），可启用/禁用、重载、编辑插件并查看加载错误。
- **公平抽取历史** — 自动记录每位同学的累计抽取次数，并通过 `history_counts` 传给插件，供 `secRandom.py` 模拟 SecRandom 的动态权重；可在插件管理中一键清空。
- **图形化设置** — 提供直观的设置对话框（`settings_dialog.py`），方便管理名单和偏好。
- **防拖堂** — 支持两种下课触发方式：按星期分组的下课时间，或按学科课程表（`subject_schedule.json`，格式 `{"学科": [{"weekday": "Mon", "time": "HH:MM-HH:MM"}, ...]}`，可在设置中多选要启用防拖堂的学科）。勾选学科后只按课程表触发，按星期的时间不再生效。下课后可延迟 N 分钟再弹窗，等待期间按 Ctrl+Shift+C 取消；下课行为可选「保持安静」全屏页、模拟蓝屏或模拟进程异常，并可在设置中选择防拖堂后是否结束演示进程（默认开启）。
- **配置开箱即用** — `pet_config.json` / `dismiss_config.json` 缺失时自动生成默认配置，首次运行无需手动准备；课程表 `subject_schedule.json` 按需创建。桌宠的行走时间表与气泡提醒合并保存在同一个 `pet_config.json` 中。
- **开机自启** — 支持配置开机自动运行（`autostart.py`），随开随用。
- **自动更新** — 内置更新检查模块（`updater.py`），启动时自动检查，也可从菜单「帮助 → 检查更新…」手动检查。
- **运行日志** — 启动环境、抽取、更新、防拖堂、插件和未捕获异常都会写入轮转日志（`logs/name_picker.log`）；菜单「帮助 → 打开日志文件夹」可直接定位，日志级别可用环境变量调整。
- **问题反馈** — 菜单「帮助 → 报告问题」可直接打开官网反馈页面。

---

## 🛠️ 技术栈

| 层级 | 技术 |
|------|------|
| 语言 | Python 3 |
| GUI 框架 | PyQt5（基于 `.ui` 文件构建界面） |
| 动画资源 | PNG 序列帧 + SVG 动画（`pet_walk.svg`，60fps 交叉补间） |
| 插件机制 | 自定义 `plugins.py` 模块 |

---

## 🚀 快速开始

### 环境要求

- Python 3.8 或更高版本
- 支持 Windows / macOS / Linux（桌面环境）

### 安装与运行

```bash
# 1. 克隆仓库
git clone https://github.com/zfscjch/name_picker.git
cd name_picker

# 2. 安装 GUI 依赖（二选一）
pip install -r requirements.txt

# 3. 进入客户端目录并启动
cd client
python -m name_picker
```

---

## ⚙️ 配置文件

首次启动（或配置文件被删除后重启）会自动生成 `pet_config.json` / `dismiss_config.json`；其它配置按需生成或使用默认值：

| 文件 | 作用 | 缺失时 |
|------|------|--------|
| `client/pet_config.json` | 桌宠行走时间表 + 气泡提醒 | 自动生成默认配置；若存在旧版 `pet_walk.json` / `pet_reminders.json`，会先合并迁移 |
| `client/dismiss_config.json` | 防拖堂开关、下课时间、演示进程、下课行为（保持安静页 / 模拟蓝屏 / 模拟进程异常）、延迟分钟数、启用防拖堂的学科与是否结束演示进程 | 自动生成默认配置 |
| `client/subject_schedule.json` | 按学科防拖堂用的课程表，格式 `{"学科": [{"weekday": "Mon", "time": "HH:MM-HH:MM"}, ...]}` | 视为空课程表；在设置对话框中填写后生成 |
| `client/plugins_config.json` | 插件启用/禁用状态 | 不存在时默认全部启用；在插件管理界面修改后自动生成 |

`pet_config.json` 结构示例：

```json
{
  "walk": {
    "walk_speed": 5,
    "walk_time_ranges": [{"start": "07:55", "end": "08:00"}]
  },
  "reminders": [
    {"start": "08:00", "end": "09:20", "text": "早上好！", "duration": 6},
    {"time": "14:00", "text": "下午上课啦", "duration": 6}
  ]
}
```

- `walk.walk_time_ranges`：桌宠只在这些时间段内散步，`start` / `end` 为 `HH:MM`，支持跨零点（如 `22:00` ~ `01:00`）；空列表表示不按时间表散步。
- `walk.walk_speed`：每 50ms 移动的像素数（最小 1）。
- `reminders`：区间式用 `start` + `end`，定点式用 `time`；`duration` 为气泡显示秒数。
- 以上配置文件都属于本机配置（已加入 `.gitignore`），由程序自动维护，删掉后会重新生成（课程表除外，删掉后需重新填写）。
- 打包后的程序把配置放在程序目录下（PyInstaller 6 的 `_internal` 子目录），升级时会保留用户配置。

`subject_schedule.json`（按学科防拖堂用）结构示例：

```json
{
  "语文": [
    {"weekday": "Mon", "time": "08:00-08:40"},
    {"weekday": "Wed", "time": "09:30-10:10"},
    {"weekday": "Fri", "time": "14:00-14:40"}
  ],
  "数学": [
    {"weekday": "Tue", "time": "08:50-09:30"},
    {"weekday": "Thu", "time": "10:20-11:00"}
  ]
}
```

每条课程包含 `weekday`（周几，可用 `Mon`/`Tue`/`Wed`/`Thu`/`Fri`/`Sat`/`Sun`，也可写 `周一`…`周日`；同一天多节或同一时间多天可写 `"Mon/Wed"` 或用数组）和 `time`（`上课时间-下课时间`，24 小时制 `HH:MM`）。程序只在当天星期几匹配的课程结束时间触发；哪些学科要启用防拖堂在「设置 → 防拖堂设置… → 按学科防拖堂」中勾选。**勾选了任意学科后，按星期分组的下课时间会整组忽略，只按课程表触发**；要恢复按星期触发，取消所有学科勾选即可。该文件属于本机配置（已加入 `.gitignore`），可直接编辑，也可以在设置对话框里编辑 JSON 后保存；旧版只写时间段字符串的课程表仍兼容，会按每天生效处理。

`dismiss_config.json` 的 `kill_presentation_processes`（设置中的「防拖堂后结束演示进程」）控制是否在防拖堂时结束演示进程，默认 `true`：保持安静页 / 蓝屏在关闭后结束，模拟进程异常（WER）在弹出时结束；设为 `false` 则只弹窗、不结束任何进程。

---

## 🧾 日志

客户端和官网服务端都会把运行信息写入轮转日志，方便排查问题：

| 位置 | 文件 | 轮转策略 | 记录内容 |
|------|------|----------|----------|
| 客户端程序目录（源码运行为 `client/`） | `logs/name_picker.log` | 2 MB × 5 份 | 启动环境、抽取结果概况、更新、防拖堂、插件、未捕获异常等 |
| 客户端程序目录 | `logs/crash.log` | 追加 | 段错误等硬崩溃时的 Python 调用栈（faulthandler） |
| 服务端目录 | `logs/server.log` | 5 MB × 10 份 | 启动信息、建议提交、封禁、HTTP 异常等 |

- 客户端菜单「帮助 → 打开日志文件夹」可直接打开日志目录；「帮助 → 版本信息」中也会显示当前日志文件路径。
- 程序目录不可写（例如装在 `Program Files`）时，客户端会自动改用 `%LOCALAPPDATA%\NamePickerPet\logs`。
- 客户端会捕获 `sys.excepthook` / 线程未捕获异常 / Qt 的 warning 及以上消息，打包后没有控制台也能留下现场。
- 可用环境变量调整（重启后生效）：

  | 变量 | 作用 |
  |------|------|
  | `NAME_PICKER_LOG_LEVEL` | 客户端日志级别：`DEBUG` / `INFO` / `WARNING` / `ERROR`，默认 `INFO` |
  | `NAME_PICKER_LOG_DIR` | 客户端日志目录（覆盖默认位置） |
  | `SERVER_LOG_LEVEL` | 服务端日志级别，默认 `INFO` |
  | `SERVER_LOG_DIR` | 服务端日志目录 |
  | `SERVER_ACCESS_LOG` | 设为 `1` 时把逐条 HTTP 访问日志也写入 `server.log`（默认关闭） |

打包后的客户端日志位于 `dist/name_picker/logs/`（与 exe 同级）；日志属于本机文件，已加入 `.gitignore`，反馈问题时可连同 `name_picker.log` 一起提供。

---

## 📁 项目结构

```
name_picker/
├── client/
│   ├── name_picker/
│   │   ├── __init__.py
│   │   ├── __main__.py          # 程序入口
│   │   ├── autostart.py         # 开机自启逻辑
│   │   ├── config.py            # 配置管理
│   │   ├── dismiss.py           # 窗口关闭/隐藏处理
│   │   ├── log.py               # 统一日志（轮转文件 + 未捕获异常钩子）
│   │   ├── main_window.py       # 主窗口逻辑
│   │   ├── pet_config.py        # 桌宠配置（pet_config.json 读写 / 旧文件迁移）
│   │   ├── plugins.py           # 插件系统
│   │   ├── settings_dialog.py   # 设置对话框（含按学科防拖堂）
│   │   ├── updater.py           # 更新检查
│   │   ├── utils.py             # 通用工具函数
│   │   └── widgets/             # 自定义界面组件（含 plugin_window.py 插件管理）
│   ├── admin_window.ui          # Qt Designer 界面文件（管理员）
│   ├── dismiss_config.json      # 防拖堂配置（缺失时自动生成）
│   ├── main_window.ui           # Qt Designer 界面文件（主窗口）
│   ├── name_picker.py           # 客户端启动脚本
│   ├── pet.png                  # 宠物静态图
│   ├── pet_actions.png          # 互动动作帧（待机/招手/睡觉/学习/敲鼓/举鱼）
│   ├── pet_config.json          # 桌宠配置：行走时间表 + 气泡提醒（缺失时自动生成）
│   ├── pet_walk_*.png           # 宠物行走动画帧（8 帧原画，兜底用）
│   ├── pet_walk.svg             # 60fps 行走动画（utils/build_pet_walk_svg.py 生成）
│   ├── plugin_window.ui         # Qt Designer 界面文件（插件管理）
│   ├── plugins_config.json      # 插件启停状态（首次修改后生成）
│   └── subject_schedule.json    # 课程表：{"学科": [{"weekday": "Mon", "time": "HH:MM-HH:MM"}]}
├── utils/
│   ├── build_pet_actions.py     # 从 pics/All.webp 生成 pet_actions.png
│   └── build_pet_walk_svg.py    # 把 8 帧原画合成为 pet_walk.svg
├── .gitignore
└── LICENSE
```

---

## 🧩 插件开发

`client/plugins/` 下的每个 `.py` 文件都会被自动加载（文件名以 `_` 开头除外）。插件模块可以声明：

- `PLUGIN_NAME` / `PRIORITY` / `DESCRIPTION`：显示名称、优先级（越大越先尝试）和说明。
- `should_use(context) -> bool`：返回 `False` 时跳过本插件。
- `pick(candidates, k, context) -> list[str] | None`：返回长度为 `k` 且不重复的姓名列表即生效；返回 `None` 则交给下一个插件。

`context` 包含 `mode`、`mode_text`、`groups`、`count`、`total_records`、`candidate_count`、`version`、`history_counts`、`history_total`、`say()`、`hide_ui()`。其中：

- `candidates` 为当前候选人的字典列表（`name` / `group` / `weight`）。
- `history_counts` 为 `{姓名: 累计抽取次数}`，由主程序在每次抽取后记录并随名单保存；`secRandom.py` 用它模拟 SecRandom 的动态权重，没有历史数据时回退到 `weight` 加权随机。

主界面「设置 → 插件管理…」或底部「插件管理」按钮可打开插件管理界面，在那里启用/禁用插件、重新加载、打开插件目录、编辑插件，并清空抽取历史。启停状态保存在 `client/plugins_config.json`。

---

## 🤝 贡献指南

欢迎提交 Issue 或 Pull Request。如果你发现了 Bug 或有功能建议，请在 [Issues](https://github.com/zfscjch/name_picker/issues) 中提出。

---

## 📄 许可证

本项目采用仓库根目录 `LICENSE` 文件中声明的许可证。