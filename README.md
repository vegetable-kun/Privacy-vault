# Privacy Vault（Privacy-vault）

Privacy Vault 是一个在本机终端运行的加密凭据管理器。它默认在交互式终端中进入全屏 Textual TUI，也保留了适合脚本、管道或轻量终端的行式 `--cli` 界面。所有凭据只写入一个加密库文件（默认 `~/.vault`，可用 `--vault` 或 `VAULT_PATH` 指定），不需要服务端、账户或网络连接。

项目由模块化包 `privacy_vault/` 与薄入口脚本 `vault.py` 组成，同时支持 `python -m privacy_vault` 启动。

> **依赖说明**：加密与密钥派生使用第三方库 [`cryptography`](https://pypi.org/project/cryptography/)（底层为 OpenSSL），全屏界面使用 [`Textual`](https://pypi.org/project/textual/)。仅使用行式界面（`--cli`）时不会加载 Textual。
>
> **仓库卫生提醒**：真实密码库（`.vault` 或 `*.vault`）及其备份绝不应提交到 Git。`.gitignore` 已默认忽略 `.vault`、`*.vault`、`.vault*.bak*`、`*.vault.bak*` 与 `.venv/`。

## 功能概览

- **默认全屏 TUI 工作台**：在交互式终端中进入三栏界面（左平台、中条目表、右详情），操作结果原地刷新；终端变窄时自动切换为两栏或单栏布局。管道、重定向等非 TTY 环境会自动回退到行式 REPL，也可用 `--cli` / `--tui` 强制选择。
- **按平台管理凭据**：按平台（如 `github`、`aws`）组织条目，每条包含 `id`、`username`、`password`、`title`、`url`、`tags`、`notes` 以及自由键值表 `fields`。
- **本地加密与原子写入**：主密码保护下的所有落盘内容均为密文，文件权限强制 `0600`，修改立即保存并通过原子替换落盘。
- **密码默认掩码**：TUI 中密码与自定义字段值固定显示 8 个圆点，按 `Space` 可临时揭示；一键复制到剪贴板并在 30 秒后条件自动清除。TUI 内不提供“打印密码到终端”。
- **内置密码生成器**：建库、行式密码输入（输入 `gen`）和 TUI 表单（`F2`）均可生成强随机密码，支持长度与字符集选择、预览、重新生成和一键回填。
- **安全防护细节**：`F9` 手动锁屏需要重新验证主密码，连续错 3 次自动退出；外部进程修改库文件时会提示并以三选框处理，不会悄悄覆盖。
- **导入导出与双语界面**：支持 JSON、通用 CSV 以及 Firefox / Chrome / Edge 导出的浏览器 CSV；中英双语可一键切换，提供 Standard / Vim 双键位与 21 套 Textual 配色主题。

## 安装与运行环境

运行需要 Python `3.10+`（开发与测试覆盖 Python `3.12` 和 `3.14`）。建议用系统 Python 创建独立虚拟环境，再安装依赖：

```sh
cd /path/to/Privacy-vault
/usr/bin/python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Linux 下如需使用剪贴板复制，请安装 `xclip` 或 `xsel`（二选一即可）。Wayland 会话若未提供兼容层，复制功能只会提示不可用，不会把密码打印出来兜底：

```sh
# Debian / Ubuntu 二选一：
sudo apt install xclip
sudo apt install xsel
```

### Windows 单文件 exe

项目通过 GitHub Actions 在 `windows-latest` 上自动测试并打包单文件控制台程序 `PrivacyVault.exe`，同时生成 `SHA256SUMS.txt`。安装包可在 [Releases](https://github.com/vegetable-kun/Privacy-vault/releases/latest) 页面下载；下载后可用 `CertUtil -hashfile PrivacyVault.exe SHA256` 核对校验值。

exe 保留完整 TUI 与 `--cli` 功能，默认库路径为 `%USERPROFILE%\.vault`，也可用 `--vault` 指定。单文件每次启动需要先解压到临时目录，冷启动会慢约 1–3 秒；未签名程序可能触发 SmartScreen 提示，请在 Windows Terminal 或新版 conhost 中运行。构建配置、自动发布规则与校验步骤见 [`wiki.md`](./wiki.md)。

## 快速开始

### 启动方式

安装完成后，按使用场景选择命令启动即可：

```sh
# 默认打开 ~/.vault，并在交互终端进入全屏 TUI
.venv/bin/python vault.py

# 使用项目目录下的库文件（注意：这不是默认的 ~/.vault）
.venv/bin/python vault.py --vault ./.vault

# 以模块方式运行（等价入口）
.venv/bin/python -m privacy_vault --vault ./.vault

# 强制行式 REPL，或强制全屏 TUI
.venv/bin/python vault.py --vault ./.vault --cli
.venv/bin/python vault.py --vault ./.vault --tui

# 指定本次启动的键位方案或配色主题
.venv/bin/python vault.py --keymap vim --theme dracula
```

### 库文件路径优先级

库文件路径从高到低按以下顺序确定；若首次打开时目标文件不存在，程序会先询问是否初始化新库：

| 优先级 | 来源 | 说明 |
| ------ | ---- | ---- |
| 1 | `--vault PATH` | 命令行显式指定，自动展开 `~` |
| 2 | `VAULT_PATH` 环境变量 | 未传 `--vault` 时使用 |
| 3 | `~/.vault` | 两者都未指定时的默认路径 |

### TUI 与行式 REPL 自动分流

| 场景 | 行为 |
| ---- | ---- |
| 默认模式，stdin 与 stdout 均为 TTY，且已安装 Textual | 在普通终端完成解锁/建库后进入全屏 TUI |
| 默认模式，stdin 或 stdout 不是 TTY | 自动进入行式 REPL |
| 默认模式，TTY 环境但未安装 Textual | stderr 给出提示后回退行式 REPL |
| `--cli` / `--tui` | 强制行式 REPL / 强制全屏 TUI；`--tui` 在非 TTY 环境返回退出码 `2`，缺少 Textual 返回 `1` |

### 常用命令行参数

| 参数 | 说明 |
| ---- | ---- |
| `--vault PATH` | 指定库文件路径，覆盖 `VAULT_PATH` 与默认 `~/.vault` |
| `--lang {zh,en}` | 覆盖启动阶段界面语言 |
| `--cli` / `--tui` | 强制行式界面或全屏 TUI（二者互斥） |
| `--keymap {standard,vim}` | 指定本次启动的 TUI 初始键位方案，默认读取偏好或 `standard` |
| `--theme NAME` | 指定本次启动的 TUI 配色主题（Textual 内置主题名），非法名称回退到偏好或默认值 |
| `--version` | 打印程序版本号并退出 |
| `--self-test` | 离线自检加密库与 TUI 模块，不读写任何密码库；成功末尾输出 `OK` |
| `-h` / `--help` | 查看完整命令行帮助 |

## 全屏 TUI 指南

解锁与首次建库仍在普通终端中完成（主密码通过 `getpass` 隐藏输入）；进入 TUI 后界面运行在终端备用屏幕中，按 `Ctrl+Q` 干净退出后自动恢复原终端画面。

### 响应式布局

| 终端宽度 | 布局形态 |
| -------- | -------- |
| `>= 100` 列 | 三栏：左平台列表、中条目表格、右详情面板；按 `Enter` 编辑选中条目 |
| `72–99` 列 | 隐藏右详情栏，按 `Enter` 弹出详情模态框 |
| `< 72` 列 | 单栏：隐藏左平台栏，表格带“平台”列，按 `p` 打开平台选择器 |

### 密码掩码、揭示与剪贴板

TUI 详情面板中的 `password` 与全部 `fields` 值默认显示为固定 8 个圆点 `••••••••`，不暴露真实长度；`username`、`title`、`url`、`tags`、`notes`、`id`、`updated_at` 正常显示，条目表格本身不显示密码列。

1. 聚焦详情字段按 `Space` 切换揭示当前字段；切换条目或平台、打开任意弹窗、按 `F9` 锁屏、窗口失焦再回来，都会立即恢复全部掩码。
2. 按 `c`（Vim 可为 `y`）复制密码，按 `Shift+C`（Vim 为 `Y`/`C`）复制当前详情字段值。Linux 下密码经 stdin 管道传给 `xclip`/`xsel`，不会出现在命令行参数中；Windows 下使用系统 Win32 剪贴板 API。
3. 复制后独立后台子进程会在 30 秒后检查剪贴板，只有内容仍等于刚复制的密码时才清空，不会覆盖你后来复制的内容；状态栏会显示倒计时。即使退出 TUI，清理子进程仍会照常完成。

### Standard 与 Vim 双键位

按 `F8` 可随时切换键位方案，底部快捷键栏与 `?` 帮助面板会同步显示当前模式的按键。输入框聚焦时所有字母键只用于打字，不会误触发快捷键；删除条目或平台都会弹出确认框，默认焦点在“取消”。

| 功能 | Standard | Vim（非输入状态） |
| ---- | -------- | ----------------- |
| 上下移动 | `↑` / `↓` | `k` / `j`（或 `↑`/`↓`） |
| 切换焦点栏（左平台 / 中表格 / 右详情） | `Tab` / `Shift+Tab` | `h` / `l`（或 `Tab`） |
| 跳首行 / 末行 | `Home` / `End` | `gg` / `G` |
| 新增条目 | `a` | `a` |
| 编辑选中条目 | `e` / `Enter` | `i` / `e` |
| 删除选中条目（弹确认框） | `d` / `Delete` | `dd` |
| 复制密码 / 复制字段值 | `c` 复制密码；`C` 复制当前详情字段值 | `y` 或 `c` 复制密码；`Y` / `C` 复制当前详情字段值 |
| 查看详情弹窗 / 平台选择器 | `v` 弹详情窗；`p` 平台选择器（任意宽度可用） | `v` 弹详情窗；`p` 平台选择器 |
| 搜索（即输即筛） | `/`（`Ctrl+F` 切换全部/当前平台范围） | `/`（`Ctrl+F` 切范围） |
| 平台管理（重命名/删除平台） | `m` | `m` |
| 导入 / 导出 | `F5` / `F6`（也可点顶栏按钮或 `Ctrl+P`） | `F5` / `F6` |
| 修改主密码 / 锁屏 | `F4` / `F9` | `F4` / `F9` |
| 帮助 / 语言 / 键位切换 / 配色 | `?` / `F7` / `F8` / `F10` | `?` / `F7` / `F8` / `F10` |

搜索使用关键字子串搜索（即输即筛），范围覆盖平台名、账号、标题、网址、标签、备注与 `fields` 键值，不会搜索密码明文。`Ctrl+P` 打开命令面板，可执行条目增删改、导入导出、改密、锁屏、语言/键位/配色切换和退出等操作。

### 条目表单与密码生成器

新增和编辑条目都使用所见即所得表单：弹窗直接预填当前值，删空文本即把该字段保存为空（`tags` 保存为 `[]`）。`username` 必须非空，密码允许为空且保留原始空格；自定义字段以“键 / 值 / 删除”行列表编辑，键名会自动校验并防止重复。

在条目表单或修改主密码弹窗中按 `F2` 打开密码生成器：长度 `8～128`（默认 `20`），支持全字符集、字母数字、纯字母三种模式；可重新生成候选密码并回填到对应密码框。密码框默认掩码，按 `F3` 或点击显隐按钮可临时查看，失焦后自动恢复掩码。

### 自动保存与外部修改检测

所有编辑、删除、导入、改主密码和切换语言操作都会立即原子写盘（`0600`），状态栏显示最近保存时间，无需手动保存。

程序每 5 秒轻量检查库文件的修改时间与大小，发现外部改动时只在状态栏亮起琥珀色警告，不打断输入。当你提交写操作时若检测到外部修改，会先弹出三选对话框：**加载磁盘版本**（用当前主密码解密磁盘内容）、**用我的版本覆盖磁盘**，或**取消**本次操作。

### 手动锁屏（`F9`）

按 `F9` 会立即收回所有临时揭示、清空搜索词并覆盖完全不透明的锁屏界面；`Esc`、`F9`、`q`、`Ctrl+C` 均无法绕过解锁。输入主密码验证在后台执行，失败带 1.5–2.5 秒随机延迟，连续错 3 次自动退出 TUI 并返回退出码 `2`。程序不提供空闲自动锁定，离开座位请手动按 `F9` 或 `Ctrl+Q` 退出。

### 配色主题与界面语言

`F7` 在中文与英文之间切换界面语言，并持久化到密码库；`F10` 打开 21 套 Textual 内置配色主题的选择列表（不是循环切换），用 `↑↓` 实时预览、`Enter` 应用并保存、`Esc` 取消并还原。也可通过 `--theme dracula` 在启动时指定主题，或按 `F10` 后在列表中切换。

键位与主题属于非秘密偏好，保存在 `ui.json` 中并自动合并读写：Linux 默认位于 `~/.config/privacy-vault/ui.json`（设置了 `XDG_CONFIG_HOME` 时优先使用该目录），Windows 位于 `%APPDATA%\privacy-vault\ui.json`。

### 导入向导与明文导出

按 `F5` 打开导入向导：选择格式与文件路径（路径框内按 `Tab` 可补全），程序在后台解析并展示新增、重复、冲突与非法条数，以及前 50 条不含密码列的只读预览；选择冲突策略（跳过 / 覆盖密码 / 新旧都保留）后，点击“确认导入”或按 `Ctrl+Y` 提交。

按 `F6` 打开明文导出弹窗：可选择 JSON 或 CSV 并修改路径，必须手动勾选“已了解导出包含未加密明文密码”后才允许导出；目标已存在时会确认覆盖，并禁止把导出写到当前加密库文件本身。导出文件以 `0600` 原子写入，默认生成在用户家目录，不会默认写进项目仓库。

## 行式菜单（`--cli` / 非 TTY 回退）

在 `--cli`、非交互终端自动回退或缺少 Textual 时，解锁后会进入如下菜单。编号与代码保持一致，输入 `0` 退出并自动保存：

```text
==== 密钥库菜单 ====        (英文: ==== Secrets Vault Menu ====)
1) 列出所有平台
2) 查看某平台下的条目
3) 新增条目
4) 修改条目
5) 删除条目
6) 获取密钥
7) 搜索
8) 重命名/删除平台
9) 修改主密码
10) 导入/导出
11) 切换语言（当前：zh）
0) 退出（自动保存；直接按 q 也立即退出）
```

日常使用时记住几条约定即可：主菜单空回车不会退出，只会重新打印菜单；输入 `Ctrl+C` 第一次给出警告，第二次才保存退出。条目选择支持完整 `id`、`id` 前缀（至少 4 位）、从 1 开始的序号或账号子串；匹配到多条时会列出候选，不会擅自选择第一条。行式修改条目遵循“留空保留、输入 `-` 清空”的规则，账号不允许清空；密码提示输入 `gen` 可调用生成器。完整的逐项操作说明见 [`wiki.md`](./wiki.md)。

## 导入与导出

TUI 的导入向导、导出弹窗与行式菜单 `10) 导入/导出` 共用同一套解析、去重、冲突和原子写入逻辑。导入支持 JSON、通用 CSV 以及 Firefox / Chrome / Edge 导出的密码 CSV；重复项按 `(platform, username, url, password)` 识别并跳过，同 `(platform, username, url)` 但密码不同的条目会按 `skip`（跳过）、`overwrite`（只更新旧条目密码）、`keep`（作为新条目追加）三种策略处理。

通用 CSV 的列为 `platform, username, password, title, url, tags, notes, fields`，其中 `tags` 用分号分隔，`fields` 以 JSON 对象字符串保存。浏览器 CSV 会根据表头自动识别 Firefox 或 Chrome/Edge，导入时按网址主域推导平台名并在备注标记来源；Firefox 可在 `about:logins` 导出，Chrome 在 `chrome://settings/passwords` 导出，Edge 在 `edge://settings/passwords` 导出。浏览器导出的 CSV 与 JSON/CSV 导出文件都是明文，导入或导出完成后请妥善删除。

## 主密码与安全须知

主密码是打开密码库的唯一凭证。程序允许的最短主密码为 2 位，但强烈建议使用 12 位以上的随机密码或使用内置生成器；普通解锁与锁屏验证连续失败 3 次会退出，失败之间带有 1.5–2.5 秒随机延迟。密码库使用 Scrypt 派生密钥与 AES-256-GCM 加密，保存时每次生成新的随机 nonce，并以 `0600` 权限原子写入。

在把 Privacy Vault 作为唯一凭据库之前，请知悉以下边界：

- 库文件保护的是**静态落盘**内容；如果操作系统已被入侵、存在键盘记录器或能读取进程内存的恶意程序，解锁后的明文与密钥仍可能泄露。
- TUI 不会把密码打印到终端；`F9` 锁屏只遮挡界面并收回临时揭示，不会销毁内存中的密钥，也不提供空闲自动锁定。
- 复制到剪贴板的密码在 X11 等共享剪贴板环境中 30 秒内仍可能被同机其他程序读取；自动清除仅当剪贴板内容未被覆盖时生效。
- `--cli` 选择“打印到终端”后，密码可能留在终端回滚缓冲区或会话录制中；`Ctrl+L` 不一定清除滚屏历史。
- JSON/CSV 导出文件与浏览器 CSV 均为明文；忘记主密码没有任何找回或后门机制，请把主密码和 `.vault` 密文备份分别妥善保管在可靠的离线位置。
- 请定期把 `.vault` 密文复制到可信的离线介质；不要把 `.vault`、导出文件或备份提交到 Git 或公共云盘。

更完整的威胁模型、实现细节与配置说明见 [`wiki.md`](./wiki.md)。

## 目录与模块结构

```text
Privacy-vault/
  vault.py                        # 薄入口脚本（re-export 公共 API，兼容旧版 import vault）
  requirements.txt                # cryptography>=51.0.1, textual>=8.2.8,<9.0
  requirements-build.txt          # 构建依赖锁定（pyinstaller==6.22.3）
  README.md                       # 项目主页与新用户指南
  wiki.md                         # 面向 AI Agent / 维护者的技术交接文档
  .gitignore                      # 忽略 .vault / *.vault / *.bak* / .venv 等
  privacy_vault/
    __init__.py                   # 包导出
    __main__.py                   # 支持 python -m privacy_vault
    constants.py                  # 程序版本号 APP_VERSION、v2 格式常量、Scrypt 参数、主密码与剪贴板常量
    crypto.py                     # v2 AES-256-GCM + Scrypt、头部打包与白名单校验
    legacy_v1.py                  # 仅用于迁移解密的 v1 只读模块（无任何 v1 加密函数）
    migration.py                  # v1→v2 迁移：0600 备份、原子写、磁盘重读校验、失败回滚
    storage.py                    # Vault 数据模型、0600 原子持久化、条目选择器解析
    service.py                    # 非交互纯业务层（无 input/print）与 VaultSession 并发/冲突管理
    passwords.py                  # secrets 密码生成器与 gen 交互流程
    clipboard.py                  # 剪贴板：Linux xclip/xsel + Windows Win32 ctypes 后端、独立后台延时条件清理子进程
    io.py                         # 终端 IO、原始模式读取（Windows 无 termios 时降级为 readline）、颜色检测、last_msg 状态高亮
    importers.py                  # JSON/CSV/浏览器 CSV 导入导出与去重冲突引擎
    commands.py                   # --cli 菜单命令 handler (cmd_*)，部分复用 service
    cli.py                        # COMMANDS 注册表、REPL、argparse（--version/--self-test/--theme）、TTY 分流与 --clipboard-clean 入口
    i18n.py                       # 中英文文案与启动语言检测（含全部 tui.* 文案）
    tui/                          # Textual 全屏 TUI（延迟导入，--cli 不依赖）
      __init__.py                 # 导出 run_tui 入口
      app.py                      # VaultApp 主应用、全局快捷键（含 F10 主题选择弹窗）、自动保存与冲突处理、轮询计时器
      main_screen.py              # 三栏工作台、搜索过滤、掩码详情、Standard/Vim 分发与窄屏适配
      forms.py                    # 所见即所得条目表单、密码生成器、平台管理、修改主密码弹窗
      io_wizard.py                # 导入暂存向导（Tab 路径补全、无密码预览、Ctrl+Y）与导出弹窗
      modals.py                   # 基础模态框、确认框、详情弹窗、命令面板、配色主题选择弹窗、外部修改三选弹窗
      lock.py                     # F9 锁屏覆盖层（后台 Scrypt 验证、3 次失败退出码 2）
      widgets.py                  # 掩码常量与自定义列表/表格辅助
      keymaps.py                  # Standard/Vim 键位表、Footer 动作与快捷键元数据
      prefs.py                    # 非秘密 UI 偏好读写：ui.json 路径（XDG / %APPDATA%）与原子合并写入
      themes.py                   # 21 套 Textual 内置配色主题清单、显示顺序、偏好读写
      theme.py                    # 集中 CSS 主题与响应式样式（全部走主题颜色变量）
  packaging/
    privacy-vault.spec            # PyInstaller 单文件 console exe 打包配置（Windows；含图标与版本资源）
    privacy-vault.ico             # 多尺寸 Windows 应用图标（16–256 px）
    icon.png                      # 图标源图（512 px）
    version_info.txt              # Windows 文件属性版本资源（须与 APP_VERSION 一致）
  .github/workflows/
    windows-build.yml             # Windows CI（仅 3.12）：测试 → 构建 exe → --version/--help/--self-test 冒烟 → SHA256SUMS → artifact；main 构建成功后独立最小权限 job 按 APP_VERSION 自动建 tag 发 Release（已发布则跳过）
  tests/
    _legacy_fixture.py            # 测试专用 v1 加密夹具（原算法原样复制，仅测试用）
    test_vault.py                 # Vault/REPL 回归测试 + 全量测试聚合入口
    test_crypto_format.py         # FIPS-197、独立参考 GCM 对拍、头部白名单、0600 测试
    test_migration.py             # v1 金标准向量、迁移、取消、回滚与退出码测试
    test_import_export.py         # dry-run 不污染内存、去重冲突策略、CSV JSON fields 与权限
    test_cli_commands.py          # 选择器、修改清空语义、剪贴板 mock、REPL、TTY 与启动分流策略
    test_passwords_and_fields.py  # 密码生成器、主密码 gen 流程与自定义 fields 编辑
    test_service.py               # service 纯业务层、VaultSession 外部修改阻断与回滚测试
    test_tui_app.py               # TUI 无头测试：三栏/响应式、双键位、掩码/剪贴板、搜索、命令面板、CLI 分流
    test_themes.py                # 配色主题：21 套清单、持久化合并、F10 打开选择弹窗、预览/取消/应用、--theme 透传
    test_tui_forms.py             # TUI 表单、fields 校验、生成器回填、改主密码、F9 锁屏、弹窗尺寸边界测试
    test_tui_io.py                # TUI 导入预览无密码列、Ctrl+Y/Tab 补全、导出勾选与覆盖保护测试
    test_windows_support.py       # Windows 兼容路径单测：Win32 剪贴板分发、冻结态 --clipboard-clean、APPDATA 路径、termios 降级、打包资源一致性（图标/版本资源/构建依赖）
```

## 测试

测试全部基于标准库 `unittest`，只在系统临时目录中生成合成测试库，不读取或修改真实的 `.vault`；剪贴板行为均为 mock，TUI 使用 Textual 的 `App.run_test()` 无头驱动，不需要桌面窗口或真实终端。

```sh
# 运行全部测试
.venv/bin/python -m unittest discover -s tests -v

# 兼容的聚合入口
.venv/bin/python tests/test_vault.py
```

当前共有 195 个测试方法，覆盖加密格式与标准向量、导入导出、TUI 无头交互、主题与 Windows 兼容路径；Windows CI 上有一个 POSIX `termios` 原始模式测试按平台跳过。完整测试说明与 Windows CI 细节见 [`wiki.md`](./wiki.md)。

## 文档与开发

- [`wiki.md`](./wiki.md)：面向下一位 AI Agent 与维护者的技术交接文档，覆盖架构分层、v2 文件格式、v1 迁移实现、完整行式菜单操作、测试矩阵、PyInstaller 打包以及 GitHub Actions / CI/CD 与自动发布规则。
- 命令行参数的完整列表可通过 `--help` 查看；版本号与离线环境自检分别使用 `--version` 与 `--self-test`。
- 新增业务逻辑或菜单项前，建议先阅读 `wiki.md` 中关于 `service.py` 纯业务层、`commands.py` 与 `COMMANDS` 注册表的说明。
