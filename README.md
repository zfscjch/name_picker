# Name Picker 🎲

> 一个带有宠物动画和插件系统的随机点名器桌面应用。

Name Picker 是一款用 Python 编写的轻量级桌面工具，专为课堂互动、抽奖、团队任务分配等场景设计。它不仅能快速随机抽取名字，还内置了可自定义的宠物动画和插件机制，让点名过程更有趣。

---

## ✨ 功能特性

- **随机点名** — 一键从名单中随机抽取，公平公正。
- **宠物动画** — 走路与待机、互动动作共用一张 8 列动作表，全部收在 `client/pets/`，不再单独携带 `pet_walk_*.svg` / PNG 走路素材。六套皮肤统一只取干净的朝右行走原画，朝左时水平镜像。**DeepSeek、Claude、Kimi 的行走行已用 Pillow 真正重建并写回动作表**（工具见 `tools/build_walk_sprites.py`）：前两者恢复一圈连贯的落脚—支撑—蹬地—腾空顺序并降低步频；Kimi 去掉夸张的单腿高抬膝连跳，只用四个大跨步落地姿态按 on-twos（每姿态两帧）构成八帧步行循环。其余皮肤通过 `walk.frame_order` 重排。行走按实际位移推进步态，斜走、加减速与安静模式都不会「滑步」。
- **多套桌宠外观** — 内置 **DeepSeek 蓝色大肥鱼 / 腾讯混元 / ChatGPT / Claude / Gemini / Kimi** 六套 Q 版外观，外观与各自动作（摸头、招手、跳一下、陪我学习、检查作业……）都定义在 `client/pets/pet_actions.json` 中，右键菜单「🎭 外观」可随时切换；右键菜单中的动作项直接来自 JSON 里当前外观的 `menu_label`。六套 Q 版素材来自 llm-pet（作者 ZipZipPipe），仅限非商业使用，详见 `client/NOTICE-llm-pet.md`。
- **宠物互动** — 左键抽名、中键摸头；右键可让它跳一下、陪你学习、检查作业，切换「自由散步 / 跟着鼠标 / 原地待机」。抽名结果对话框为非模态：弹出后不用关闭，直接点「再抽一次」或再次点击桌宠就能继续抽，新结果会在原对话框刷新。宠物空闲时会看向鼠标、悬停会招手打招呼、偶尔自言自语，闲着发呆还会打瞌睡；防拖堂全屏页里也有一条睡觉的大肥鱼。默认开启「🌙 安静模式」：走得更慢、待机动作更缓、更少说话，右键可切回活泼模式。
- **隐藏桌宠 / 系统托盘** — 右键桌宠「🙈 隐藏桌宠」可把全部桌宠收进系统托盘（返回键：托盘图标左键单击）。托盘右键菜单只有「隐藏桌宠 / 显示桌宠」和「退出程序」两项；桌宠隐藏后主窗口切到后台也不会自动把它弹回来。
- **桌宠克隆** — 右键任意桌宠选择「🧬 克隆桌宠」，会在旁边生成一只同外观的独立桌宠。每个实例可分别通过「🎭 外观」换装，克隆体的选择只保存在自己的内存里，不改写 `pet_actions.json` / `pet_config.json`，也不影响原始桌宠或其他克隆体；克隆体还能继续克隆。克隆体菜单的最后一项是「删除此克隆体」，只移除它自己；原始桌宠的最后一项仍是「退出程序」。克隆体是本次运行的临时实例，重启程序后不会恢复。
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
| 动画资源 | 六套 Q 版 WebP 动作表（8 列，每格 192×208，行走与动作同表） |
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

# 2. 安装依赖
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
| `client/pet_config.json` | 桌宠当前外观 + 行走时间表 + 气泡提醒 | 自动生成默认配置；若存在旧版 `pet_walk.json` / `pet_reminders.json`，会先合并迁移 |
| `client/pets/pet_actions.json` | 桌宠外观与动作定义（每个外观的动作表、动作行/帧数/帧间隔、行走节奏、右键菜单文字、台词等） | 随程序发布；缺失时桌宠无法显示动作 |
| `client/pets/pet_actions_*_chibi.webp` | 六套 Q 版外观的 9 行动作表，与 `pet_actions.json` 同目录 | 随程序发布 |
| `client/dismiss_config.json` | 防拖堂开关、下课时间、演示进程、下课行为（保持安静页 / 模拟蓝屏 / 模拟进程异常）、延迟分钟数、启用防拖堂的学科与是否结束演示进程 | 自动生成默认配置 |
| `client/subject_schedule.json` | 按学科防拖堂用的课程表，格式 `{"学科": [{"weekday": "Mon", "time": "HH:MM-HH:MM"}, ...]}` | 视为空课程表；在设置对话框中填写后生成 |
| `client/plugins_config.json` | 插件启用/禁用状态 | 不存在时默认全部启用；在插件管理界面修改后自动生成 |

`pet_config.json` 结构示例：

```json
{
  "appearance": "deepseek-chibi",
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

- `appearance`：当前桌宠外观的 `id`（对应 `pets/pet_actions.json` 里的外观）；留空或无效时使用 JSON 的 `default`（现为 `deepseek-chibi`）。
- `walk.walk_time_ranges`：桌宠只在这些时间段内散步，`start` / `end` 为 `HH:MM`，支持跨零点（如 `22:00` ~ `01:00`）；空列表表示不按时间表散步。
- `walk.walk_speed`：基准移动速度（每 50ms 的像素数，最小 1）。各外观会在 JSON 里用自己的 `speed_factor` 换算成实际步速（当前 Q 版为 ×1.8 或 ×2.4，见各皮肤配置），所以旧配置里的 `walk_speed: 5` 也能得到正常步态。
- `reminders`：区间式用 `start` + `end`，定点式用 `time`；`duration` 为气泡显示秒数。
- 以上配置文件都属于本机配置（已加入 `.gitignore`），由程序自动维护，删掉后会重新生成（课程表除外，删掉后需重新填写）。
- 打包后的程序把配置放在程序目录下（PyInstaller 6 的 `_internal` 子目录），升级时会保留用户配置。

`pets/pet_actions.json`（外观与动作定义，随程序一起发布，可直接编辑）示例：

```json
{
  "version": 3,
  "default": "deepseek-chibi",
  "appearances": [
    {
      "id": "deepseek-chibi",
      "name": "DeepSeek 蓝色大肥鱼 · Q 版",
      "pet_action": "pet_actions_deepseek_chibi.webp",
      "source": "name_picker_skin/llm-pet/pets/deepseek-chibi/spritesheet.webp",
      "walk": {
        "right_row": 1, "frames": 8, "frame_ms": 117,
        "frame_order": [0, 1, 2, 3, 4, 5, 6, 7],
        "stride_px": 168, "speed_factor": 1.8, "bob_px": 0, "bob_count": 0
      },
      "actions": [
        {"id": "idle", "row": 0, "frames": 6, "interval_ms": 180, "loop": true},
        {
          "id": "study", "name": "陪我学习", "menu_label": "📚  陪我学习",
          "row": 7, "frames": 6, "interval_ms": 180, "loop": true,
          "toggle": true, "block_walk": true, "pause_walk": true
        }
      ]
    }
  ]
}
```

- `pet_action`：动作表文件名，相对于 `client/pets/`（随包后是 `_internal/pets/`）。图片为 8 列、每格 192×208，`row` 指定第几行。`source` 只记录皮肤来源，运行时不读取。
- `walk.row` 是朝左的原始行走行，`walk.right_row` 是朝右的原始行走行；只写其中一行时，另一方向用它的水平镜像。`walk.frames` 是取该行前多少列。六套内置皮肤的左向原画都有不同程度的肢体不一致、拉伸或残影，因此 JSON 只写干净的 `right_row: 1`，朝左统一由这条原画镜像得到。
- `walk.frame_order` 是行走帧的播放顺序（0 起，指向从行走行切出的帧）。长度必须等于 `walk.frames` 或取其子集，不能越界、重复；省略或非法时退回原始顺序。重建后的 DeepSeek / Claude / Kimi 动作表已经按人体步行周期排好，因此 `frame_order` 恢复为 `[0..7]`；其他皮肤继续用顺序重排：

  | 皮肤 | `frame_order` | 说明 |
  |---|---|---|
  | DeepSeek | `[0, 1, 2, 3, 4, 5, 6, 7]` | **已重建动作表第 1、2 行**；恢复原始一圈落脚→支撑→蹬地→腾空，降低步频 |
  | 腾讯混元 | `[0, 1, 2, 3, 4, 5, 6, 7]` | 原始顺序已是连贯的步态，保留作对照 |
  | ChatGPT | `[0, 4, 1, 7, 2, 6, 3, 5]` | 两组完整的脚掌滚动相（支撑脚由前向后），去掉原顺序中的来回抖动 |
  | Claude | `[0, 1, 2, 3, 4, 5, 6, 7]` | **已重建动作表第 1、2 行**；恢复落脚→下沉→后蹬→腾空→对侧落脚的顺序，降低步频 |
  | Gemini | `[0, 2, 6, 4, 1, 5, 7, 3]` | 两组连续的后移支撑与交替落脚 |
  | Kimi | `[0, 1, 2, 3, 4, 5, 6, 7]` | **已重建动作表第 1、2 行**；由原始大跨步帧 `0, 2, 4, 6` 按每姿态两帧写回为 `0,0,2,2,4,4,6,6`，去掉夸张抬膝 |

- `walk.stride_px` 是完整步态循环前进的像素数（默认 168），`walk.speed_factor` 把 `walk.walk_speed` 换算成适合这组动作帧的步速。重建后 DeepSeek / Claude 取 `stride_px: 168, speed_factor: 1.8, frame_ms: 117`（约 2.1 步/秒）；Kimi 的 on-twos 循环取 `stride_px: 336, speed_factor: 2.4, frame_ms: 175`（约 2.9 步/秒，安静模式约 1.9 步/秒）。程序按实际移动距离推进帧相位：安静模式、斜走、提速时步伐都跟实际位移同步。没有 `stride_px` 的旧 JSON 仍按 `frame_ms` 定时播放。
- `static` 是可选的自定义静态兜底图（同样相对 `pets/`），内置六套外观不需要它；动作缺失时会退回待机帧。
- 带 `menu_label` 的动作会按 JSON 顺序出现在右键菜单里；`toggle: true` 表示开关型动作（如「陪我学习」，`menu_active_label` 是选中后的文字）。
- `block_walk` / `pause_walk` / `say` / `stop_say` / `hearts` / `jump` / `walk_boost_seconds` 等字段控制动作播放时的行为，详见 `client/name_picker/pet_appearance.py` 顶部说明。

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
│   │   ├── pet_appearance.py    # 桌宠外观与动作定义（pets/pet_actions.json 读写 / 当前外观）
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
│   ├── pet_config.json          # 桌宠配置：当前外观 + 行走时间表 + 气泡提醒（缺失时自动生成）
│   ├── pets/                    # 桌宠动作资源目录（pet_action 与 JSON 集中在此）
│   │   ├── pet_actions.json     # 六套外观：动作表、动作行/帧数/帧间隔、行走节奏、菜单文字、台词
│   │   └── pet_actions_*_chibi.webp # deepseek / hunyuan / chatgpt / claude / gemini / kimi 的 9 行动作表
│   ├── NOTICE-llm-pet.md        # 六套 Q 版宠物素材的署名与使用条件
│   ├── plugin_window.ui         # Qt Designer 界面文件（插件管理）
│   ├── plugins_config.json      # 插件启停状态（首次修改后生成）
│   └── subject_schedule.json    # 课程表：{"学科": [{"weekday": "Mon", "time": "HH:MM-HH:MM"}]}
├── tools/
│   └── build_walk_sprites.py    # 用 Pillow 从原始皮肤重建 DeepSeek / Claude / Kimi 行走行
├── previews/
│   └── walk_*.gif               # 三套重建步态的循环预览（不随客户端打包）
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
