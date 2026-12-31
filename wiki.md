# Privacy Vault 技术交接文档（wiki.md）

> **用途**：给接手本仓库的下一位 LLM / 工程师快速、准确了解项目技术栈、模块架构、测试体系、Windows 打包以及 GitHub Actions / CI/CD 全流程。
>
> **核对基线**：`main` 分支提交 `763a2a4`（v1.2.0 已发布，PR #3、PR #4 均已合并）。截至 2026-12-31 已核实：GitHub Releases 已存在 `v1.0.0`、`v1.1.0`、`v1.2.0`，其中 `v1.2.0` 由合并到 `main` 后的 CI 自动创建。当前 PR 分支把 `APP_VERSION` 与 `packaging/version_info.txt` 升至 `1.2.1`，合并后将由自动 release job 创建 `v1.2.1`。仓库地址：<https://github.com/vegetable-kun/Privacy-vault>。
>
> **权威来源顺序**：代码与 `.github/workflows/windows-build.yml` > `README.md`（面向新用户的简洁主页）> 本文档。修改代码后请同步更新本文相关章节。
>
> **安全红线（必须遵守）**：
> - 仓库根目录可能存放真实密码库 `.vault`、迁移备份 `vault-v1-backup-*.vault` 等。**严禁读取、打印、复制、提交任何 `.vault` / `*.vault` 文件或其中的密钥/密文内容**；它们已被 `.gitignore` 忽略。
> - 不要读取或输出真实密码、主密码、导出明文、剪贴板内容；测试只能使用系统临时目录中生成的合成测试库，剪贴板行为均为 mock。
> - 文档、commit、PR、CI 日志中不得写入任何秘密或本机私密路径。

## 0. 一分钟速览

- **产品**：Privacy Vault，本地优先的加密凭据管理器（命令行 REPL + Textual 全屏 TUI），无服务端、无数据库、无网络请求。
- **语言/运行时**：Python `3.10+`；本地开发/测试覆盖 Python 3.12 与 3.14；CI 只在 `windows-latest` 的 Python `3.12` 上跑。
- **核心依赖**：`cryptography>=51.0.1`（Scrypt + AES-256-GCM）、`textual>=8.2.8,<9.0`（TUI，21 套内置主题）；构建依赖锁定 `pyinstaller==6.22.3`。
- **库格式**：v2 文件，magic `VLT1`、version `2`、Scrypt 默认 `N=2^16, r=8, p=1`、AES-256-GCM、AAD `b"vault-v2"`；固定 51 字节头部 + `ciphertext||16B tag`。
- **旧版兼容**：v1（PBKDF2 + 非标准自制 GCM）只能通过显式 `--migrate` 迁移；普通打开 v1 会直接拒绝并以退出码 `3` 退出。
- **测试**：纯 `unittest`（无额外测试依赖），12 个 `test_*.py` 共 **195 个测试方法**（Windows CI 上 195 个中 skip 1 个 POSIX `termios` 原始模式测试）。
- **发布**：`.github/workflows/windows-build.yml` 在 Windows 上测试 → PyInstaller 单文件 exe → 冒烟 → SHA256 → artifact；`main` 构建成功后按 `privacy_vault/constants.py` 的 `APP_VERSION` 自动打 tag `vX.Y.Z` 并发布 Release（附件 `PrivacyVault.exe`、`SHA256SUMS.txt`）；版本已发布则跳过；手动推 `v*` tag 也支持但必须等于 `v${APP_VERSION}`。

---

## 1. 技术栈

| 类别 | 选型 / 版本 | 说明 |
| ---- | ----------- | ---- |
| 语言 | Python `3.10+` | 使用 `from __future__ import annotations`；无第三方异步框架 |
| 加密 | `cryptography>=51.0.1` | Scrypt KDF、AES-256-GCM（OpenSSL 实现）；不手写密码学原语 |
| TUI | `textual>=8.2.8,<9.0` | `App` / `Screen` / `ModalScreen` / 内置 21 主题 / `App.run_test()` 无头测试 |
| 测试 | 标准库 `unittest` | `unittest.IsolatedAsyncioTestCase` 驱动 Textual 无头测试；无 pytest 依赖 |
| 打包 | `pyinstaller==6.22.3`（`requirements-build.txt`） | Windows 单文件控制台 exe，含图标与版本资源 |
| CI/CD | GitHub Actions | `windows-build.yml`，`windows-latest` + Python `3.12`；release job 在 `ubuntu-latest` |
| 剪贴板 | Linux：`xclip`/`xsel`；Windows：纯 `ctypes` Win32 API | Linux 密码经 stdin 管道传递，不进 argv/shell；30 秒条件自动清理在独立子进程完成 |
| 终端 I/O | POSIX `termios`/`tty`；Windows 降级逐行读取 | 无 curses；颜色由 TTY + `NO_COLOR` 控制 |
| UI 偏好 | 纯 JSON `ui.json` | 只保存 `keymap`、`theme` 两个非秘密偏好；原子写入，POSIX 0600 |
| 支持平台 | Linux / Windows | Windows 有专门兼容代码与 CI；macOS 未提供剪贴板后端 |

依赖文件：
- `requirements.txt`：`cryptography>=51.0.1`、`textual>=8.2.8,<9.0`
- `requirements-build.txt`：`pyinstaller==6.22.3`（测试会校验其钉版本格式）

---

## 2. 仓库结构与入口

```text
Privacy-vault/
├── vault.py                         # 薄入口脚本：导出 main/run_repl 等公共 API 兼容 import vault；缺 cryptography 时提示安装并 exit 1
├── requirements.txt                 # 运行依赖
├── requirements-build.txt           # 构建依赖锁定
├── README.md                        # 用户手册 + 格式/安全/威胁模型/开发说明（中文）
├── wiki.md                          # 本文件：技术栈 + Actions/CI/CD 技术交接
├── .gitignore                       # 忽略 .vault、*.vault、build/、dist/、.venv/、导出文件等
├── privacy_vault/
│   ├── __init__.py                  # 导出 IO、MIN_MASTER_LEN、SCRYPT_N、Vault、create_vault、generate_password、load_vault、main、run_repl、save_vault
│   ├── __main__.py                  # python -m privacy_vault
│   ├── constants.py                 # APP_VERSION、v2 格式常量、Scrypt 参数/白名单、主密码/剪贴板策略、EXIT_BANNER
│   ├── crypto.py                    # v2 Scrypt + AES-256-GCM、51B 头部 pack/unpack 与严格白名单校验
│   ├── legacy_v1.py                 # 仅迁移用 v1 只读解密（PBKDF2-HMAC-SHA256 + 非标准 GCM），无 v1 加密函数
│   ├── migration.py                 # v1→v2：0600 排他备份、原子写、磁盘重读校验、失败回滚
│   ├── storage.py                   # Vault 数据模型、JSON 编解码、atomic_write 0600、load/save、条目选择器解析
│   ├── service.py                   # 非交互业务层（无 input/print/Textual）+ VaultSession 事务/外部修改保护
│   ├── passwords.py                 # 密码生成器（stdlib secrets）与命令行 gen 交互流程
│   ├── clipboard.py                 # 跨平台剪贴板 + 30 秒条件清理子进程；可直接 python -m privacy_vault.clipboard --clean SECONDS
│   ├── io.py                        # 终端 IO、隐藏输入、原始模式菜单读取（Windows 降级）、ANSI 颜色
│   ├── importers.py                 # JSON / 库 CSV / 浏览器 CSV 导入导出、去重与冲突策略
│   ├── commands.py                  # 行式菜单 11 个 cmd_* 交互 handler
│   ├── cli.py                       # COMMANDS 注册表、REPL、argparse、TTY 分流、--version/--self-test/--clipboard-clean
│   ├── i18n.py                      # 中英 STRINGS、t(key, lang)、启动语言检测、LABEL_STRINGS
│   └── tui/
│       ├── __init__.py              # 导出 run_tui
│       ├── app.py                   # VaultApp shell、全局快捷键、会话桥、计时器、主题/命令面板、run_tui
│       ├── main_screen.py           # 三栏工作台、响应式布局、搜索、掩码详情、Standard/Vim 键位分发
│       ├── forms.py                 # EntryFormModal、GeneratorModal、ChangeMasterModal、PlatformManageModal
│       ├── io_wizard.py             # ImportWizardModal、ExportWizardModal、路径 Tab 补全
│       ├── modals.py                # BaseModal、Confirm、Detail、PlatformPicker、ThemePicker、Help、ExternalConflict、CommandPalette
│       ├── lock.py                  # F9 不透明锁屏遮罩、后台验证、3 次失败退出码 2
│       ├── widgets.py               # PlainStatic/PlainLabel（禁止 Rich markup）、PlatformItem、DetailPanelView 掩码
│       ├── keymaps.py               # Standard/Vim 键位表与 SHORTCUTS 元数据、footer/help 生成
│       ├── prefs.py                 # ui.json 路径与原子合并读写
│       ├── themes.py                # 21 套 Textual 内置主题清单/排序/偏好
│       └── theme.py                 # 内联 Textual CSS（全走主题颜色变量）
├── packaging/
│   ├── privacy-vault.spec           # PyInstaller 单文件 console exe 配置
│   ├── privacy-vault.ico            # 多尺寸图标（16/24/32/48/64/128/256）
│   ├── icon.png                     # 512px 图标源图
│   └── version_info.txt             # Windows VSVersionInfo（须与 APP_VERSION 一致）
├── .github/workflows/windows-build.yml  # 测试 + 构建 + 冒烟 + SHA256 + artifact + 自动 Release
└── tests/
    ├── _legacy_fixture.py           # 测试专用 v1 加密夹具
    ├── test_vault.py                # Vault/REPL 回归 + 聚合入口 + 浏览器 CSV 导入
    ├── test_crypto_format.py        # FIPS-197 / 独立 GCM 对拍 / 头校验 / 0600
    ├── test_migration.py            # v1 金标准、迁移取消/回滚/退出码
    ├── test_import_export.py        # 暂存/去重/冲突/权限
    ├── test_cli_commands.py         # 选择器、清空语义、剪贴板 mock、REPL、启动分流
    ├── test_passwords_and_fields.py # 生成器、gen 流程、自定义字段
    ├── test_service.py              # service 层、VaultSession 外部修改与回滚
    ├── test_tui_app.py              # 无头 TUI 基础/布局/键位/搜索/路由
    ├── test_themes.py               # 主题清单、持久化、F10 弹窗、--theme
    ├── test_tui_forms.py            # 表单、生成器、改密、锁屏、弹窗尺寸
    ├── test_tui_io.py               # 导入/导出向导与 markup 安全
    └── test_windows_support.py      # Win32 剪贴板/冻结清理/路径/编码/termios 降级/打包一致性
```

入口：
1. `python vault.py ...` —— 薄脚本，适合直接运行与冻结打包入口（spec 的 `Analysis` 入口就是 `vault.py`）。
2. `python -m privacy_vault ...` —— 经 `privacy_vault/__main__.py` 调 `cli.main()`。
3. `privacy_vault.tui.run_tui(vault, ...)` —— 仅在全屏 TUI 路线延迟导入，`--cli` 与无头环境不依赖 Textual。

---

## 3. 架构与数据流

### 3.1 启动流程（`cli.main()`）

1. `_configure_std_streams()`：把编码非 UTF-8 的 `stdout`/`stderr`（如 Windows 重定向到 cp1252/cp936）`reconfigure(encoding="utf-8", errors="replace")`，避免中文文案触发 `UnicodeEncodeError`；真实 Windows 控制台本身 UTF-8 则跳过。
2. `_maybe_run_clipboard_cleaner(argv)`：若首个参数是隐藏入口 `--clipboard-clean SECONDS`，直接从 stdin 读取期望密码、睡 `SECONDS` 后“内容仍一致才清空”并返回（`0` 成功 / `1` 失败 / `2` 参数错误）；不进入正常启动。
3. `detect_startup_lang()`：仅用于解锁前文案；顺序 `--lang` > `LC_ALL` > `LC_MESSAGES` > `LANG`（以 `zh` 开头判中文，其余/C/POSIX 默认英文）。解锁后以库内 `vault.lang` 为准。
4. `argparse` 解析；`--self-test` 在路径处理前直接运行并退出；`--cli` 与 `--tui` 同时传由 argparse 报错退出码 `2`。
5. 解析库路径：`--vault PATH` > 环境变量 `VAULT_PATH` > `~/.vault`（`DEFAULT_VAULT_NAME = ".vault"`）。
6. `--migrate`：独立进入 `_run_migrate_cli()`，不进入 REPL/TUI。
7. 文件不存在：交互确认（`yes`/`y`）→ 输入两次新主密码（或 `gen` 生成）→ `create_vault` → 进入所选界面。
8. 文件存在：`peek_file_version()` 只看 magic + version；v1 直接打印迁移命令并返回 `3`，绝不询问密码；v2 主密码最多 3 次，`load_vault()` 失败有 1.5–2.5 秒随机抖动（`1.5 + secrets.randbelow(1000)/1000`），失败退出码 `2`。
9. `_post_unlock_interface()` 分流：
   - `--cli`：始终行式 `run_repl()`，不导入 Textual。
   - `--tui`：要求 stdin 与 stdout 均为 TTY，否则 stderr 提示 + 退出码 `2`；Textual 缺失时退出码 `1`。
   - 默认：stdin/stdout 均为 TTY 时尝试 TUI；缺 Textual 时 stderr 提示并回退 REPL；非 TTY 直接 REPL。
10. 退出时（TUI `run_tui` 与 REPL 均）打印 `EXIT_BANNER`（带仓库链接的结语）。

### 3.2 分层原则

- **业务层 `service.py`**：纯同步、非交互，不调用 `input()`/`print()`、不导入 Textual；错误用 `ServiceError(code, **params)`，界面调用 `.message(lang)` 取本地化文本。行式 `commands.py` 与 TUI（`app.py`、`forms.py`、`io_wizard.py`）共用。
- **慢操作**：TUI 中 Scrypt 密钥派生（改主密码/锁屏验证）、导入文件解析等放入后台线程（`asyncio.to_thread` / worker），避免冻结 UI；表单用 `_busy` 防重复提交。
- **TUI 模态框**：`BaseModal` 子类，显式 Esc 取消；`ConfirmModal` 默认焦点是“取消”；弹窗不通过则 `app.is_main_active` 为假（全局快捷键/命令面板在主界面不可用时不响应）。
- **渲染安全**：用户可控文本（密码、路径、标题、用户名、字段名）用 `PlainStatic` / `PlainLabel`，绝不走 Rich markup 解析，防止 `[` 注入/误解析。
- **新增菜单项（从 README 开发说明迁入）**：菜单项集中在 `privacy_vault/cli.py` 的 `COMMANDS` 注册表声明：
  ```python
  COMMANDS: list[Command] = [
      Command("menu.list_platforms", cmd_list_platforms),
      Command("menu.show_platform", cmd_show_platform, pre_arg=lambda: None),
      # ...
      Command("menu.lang", cmd_language, fmt={"lang": lambda v: v.lang}),
  ]
  ```
  - `label_key`：i18n 键，必须同时存在于 `STRINGS["en"]` 与 `STRINGS["zh"]`（测试强制校验完整性及菜单标签唯一性）。
  - `handler`：签名为 `(io, vault)` 或 `(io, vault, pre_arg)`。
  - `fmt`：模板占位符到 `vault -> value` 函数的映射（如语言项显示当前语言）。
  - `pre_arg`：传给 handler 第三个参数的取值器（默认 `None` 表示在命令内部询问用户）。
  - 退出项固定为 `0`（`menu.quit`），由 `_print_menu` / `run_repl` 单独处理，不放进 `COMMANDS`，因此菜单编号保持 `1)` 到 `11)`。
- **界面层职责**：行式界面负责 `input`/`yes`/`gen` 提示与打印；TUI 负责模态框交互、把慢操作（Scrypt、导入解析等）放到后台线程、掩码与剪贴板；TUI 文案统一在 `i18n.py` 的 `tui.*` 命名空间，测试会扫描 `privacy_vault/tui/*.py` 的 `tui.*` 字面量并校验中英键集合一致。
- **事务与外改保护 `VaultSession`**：
  - `threading.RLock` 串行化写操作；
  - `baseline` 为 `(st_mtime_ns, st_size)`；
  - `run_write(mutator, force=False, save=True)`：写前检查 `external_modified()`（若被外部修改且非 force 抛 `ServiceError("service.external_modified")`，此时内存尚未改）；快照 `data`、`lang`、`_key/_salt/_kdf_*`；mutator 或 `save_vault` 异常则完整回滚；成功保存后刷新 baseline；
  - `reload_from_disk()`：校验头部 salt 与当前 salt 一致后用内存 key 解密加载，不询问主密码；
  - TUI 每 5 秒轮询外改，冲突时弹 `ExternalConflictModal`：`reload` / `overwrite` / `cancel`。

### 3.3 数据模型（内存 / 解密后 JSON）

`Vault` dataclass 字段：`data: dict`、`lang: "en"|"zh"`、`path: Path|None`、`_key: bytes|None`、`_salt: bytes|None`、`_kdf_n_log2`、`_kdf_r`、`_kdf_p`（后 5 项 `repr=False`）。

序列化（`Vault.to_json()`）：`{"lang": ..., **data}`，`json.dumps(..., ensure_ascii=False, sort_keys=True, separators=(",", ":"))` 后 UTF-8 编码。`from_json` 要求根为 dict、`platforms` 为 dict、`lang` 合法否则回退 `en`。

典型结构：

```json
{
  "lang": "zh",
  "platforms": {
    "example": {
      "entries": [
        {
          "id": "<uuid4>",
          "title": "",
          "username": "alice",
          "password": "secret",
          "url": "https://example.com",
          "tags": [],
          "notes": "",
          "fields": {"api_key": "..."},
          "created_at": "2026-12-31T12:00:00+0800",
          "updated_at": "2026-12-31T12:00:00+0800"
        }
      ]
    }
  }
}
```

约定：
- 平台名规范化：`strip().lower()`；`_is_valid_platform` 要求非空、长度 ≤ 64、不含 `/`、`\`、`..`、不以 `.` 开头。
- 条目 `id` 为 `uuid4()`；新导入条目可 `fresh_id=True` 重新生成；`fields` 值为字符串的 dict；`tags` 为字符串列表；时间为 `time.strftime("%Y-%m-%dT%H:%M:%S%z")`。
- 行式条目选择器 `find_entry_result` 优先级：完整 `id` > `id` 前缀（长度 ≥ 4，唯一命中才算，多命中报候选）> 纯数字且 1 起始的条目序号 > `username` 大小写不敏感子串（唯一才算）；歧义不静默选第一个。

---

## 4. 加密与 v2 文件格式

### 4.1 密码学参数（`constants.py` / `crypto.py`）

| 项目 | 值 |
| ---- | -- |
| KDF | Scrypt（`cryptography.hazmat.primitives.kdf.scrypt.Scrypt`），输出 32B key |
| 默认 Scrypt 参数 | `N = 2^16 = 65536`，`r = 8`，`p = 1`（约 64 MiB 内存） |
| 头部白名单 | `n_log2` 14..18（即 N 2^14..2^18）；`r` 1..32；`p` 1..8；`128 * n * r <= 512 MiB` |
| AEAD | AES-256-GCM（`AESGCM`，OpenSSL 实现），输出 `ciphertext || 16B tag` |
| AAD | `b"vault-v2"`（同时写入头部并作为 GCM AAD 认证） |
| Salt | 16 字节随机；建库与每次修改主密码重新生成 |
| Nonce | 12 字节随机；**每次调用 `save_vault` 保存都重新生成** |
| Tag | 16 字节，附在密文末尾（`encrypt_to_bytes` 返回完整文件镜像） |

`unpack_header()` 在跑 Scrypt 之前严格校验 magic、version、kdf_id、Scrypt 参数与内存上限、salt/nonce/aad 长度与固定值、最小密文长度；任何越界/截断立即 `ValueError`，防止篡改头部触发 DoS。`validate_scrypt_params` 也单独用于建库/保存/派生时校验。

### 4.2 二进制布局（大端序，固定头部 **51 字节**）

```text
偏移   长度   字段         取值/说明
0      4      magic        b"VLT1"
4      1      version      0x02
5      1      kdf_id       0x02 = Scrypt（0x01 预留给 legacy PBKDF2，v2 不使用）
6      1      n_log2       log2(N)，默认 16，允许 14..18
7..8   2      r            u16 BE，默认 8，允许 1..32
9..10  2      p            u16 BE，默认 1，允许 1..8
11     1      salt_len     固定 16
12..27 16     salt         随机盐
28     1      nonce_len    固定 12
29..40 12     nonce        随机 nonce
41..42 2      aad_len      固定 8
43..50 8      aad          b"vault-v2"
51..   >=16   ciphertext||tag
```

`storage.py` 关键函数：
- `create_vault(path, password, lang="en")`：随机 salt + Scrypt 派生 + `save_vault`。
- `load_vault(path, password, *, sleep_fn=None)`：不存在返回 `None`；`peek_file_version` 为 1 抛 `LegacyVaultError`；头部/解密/JSON 任何失败按 `sleep_fn(_jitter())` 抖动并返回 `None`（调用方据此做“错误密码或损坏文件”提示）；成功填充 `path/_key/_salt/_kdf_*`。
- `save_vault(vault)`：用当前 key/salt 和头部 KDF 参数加密并 `atomic_write`；若未解锁/缺 salt/参数非法直接抛异常。
- `verify_current_password(vault, password)`：按库内保存的 KDF 参数与 salt 重新派生，`hmac.compare_digest` 比较；用于改主密码与锁屏验证。
- `atomic_write(path, blob)`：同目录 `tempfile.mkstemp` → 若存在 `os.fchmod(fd, 0o600)`（Windows 无 `fchmod` 跳过，依赖默认 ACL）→ 写入 + `flush` + `fsync(file)` → `os.replace` → `_ensure_0600`（`os.chmod`）→ `_fsync_dir`（打开目录 `O_RDONLY` 并 `os.fsync`，失败忽略）。导出文件同样使用该函数。

### 4.3 主密码策略

- `MIN_MASTER_LEN = 2`（硬下限），`RECOMMENDED_MASTER_LEN = 12`；< 12 会警告但确认后可用；无弱口令黑名单、无字符种类强制。
- `MAX_UNLOCK_ATTEMPTS = 3`；所有失败路径（普通解锁、锁屏验证、改密验证旧密码、迁移读 v1）使用 1.5–2.5 秒随机抖动。
- 改主密码（`service.change_master_password`）：先校验新密码长度/两次确认 → `verify_old_password` → `apply_new_master_password` 生成新 16B salt 与新 key（**沿用库内当前 KDF 参数**）→ 保存；保存失败把内存 `_key/_salt` 恢复为旧值。TUI `F4` 在后台线程执行 Scrypt + 抖动。

### 4.4 legacy v1 与迁移

- v1 格式：`PBKDF2-HMAC-SHA256`（默认 600,000 次；白名单 100,000..5,000,000），`legacy_aad = b"vault-v1"`，使用非标准自制 GCM（分组矩阵与 tag 计算不符合 FIPS-197 / NIST SP 800-38D）。
- `privacy_vault/legacy_v1.py` 只读：`derive_legacy_key`、`unpack_header_v1`（严格校验 magic/version/kdf_id=1/iters 范围/salt_len=16/nonce_len=12/aad_len=8/aad）`decrypt_v1_blob`；**没有任何 v1 加密函数**（测试用加密器在 `tests/_legacy_fixture.py`）。
- 普通 v2 代码遇 v1：`load_vault` 抛 `LegacyVaultError`；`cli.main` 在询问密码前 `peek_file_version` 就返回 `V1_REQUIRED_EXIT_CODE = 3` 并打印迁移命令（`_cli_command_for` 使用 `shlex.quote`；Windows 下提示命令的引号格式有已知小瑕疵，仅提示用途）。
- `--migrate`（`_run_migrate_cli` → `migration.py`）：
  1. 不存在返回 `1`；`peek_file_version` 坏文件返回 `2`；已是 v2 提示无需迁移并返回 `0`（幂等，不改文件）；其他非 v1 版本返回 `2`。
  2. 输入主密码最多 3 次（前两次失败后各抖动一次；第 3 次失败直接返回 `2`）；`read_v1_plaintext` 在内存解密并用 `Vault.from_json` 校验 JSON 后才算成功。
  3. 打印迁移预览（平台数、条目数、目标路径、KDF 参数）；要求输入字面量 `yes`，其他输入/EOF/Ctrl+C 均取消并返回 `1`，原文件与 mtime 不变、不产生备份。
  4. `create_encrypted_backup` 以 `os.O_CREAT | os.O_EXCL` + `0600` 写 `vault-v1-backup-YYYYMMDD-HHMMSS.vault`（同名冲突追加 `-1`、`-2`，永不覆盖/删除），并回读比对字节。
  5. 新随机 salt + 新 Scrypt key + 新随机 nonce 加密 `canonical_plaintext = Vault.from_json(pt).to_json()`，`atomic_write` 替换。
  6. 调真实 `load_vault` 从磁盘重新解密，验证 `loaded.to_json() == canonical_plaintext`。
  7. 任何替换后的失败：`atomic_write` 写回原始 v1 字节回滚，保留备份，返回退出码 `4`。

---

## 5. CLI 参数、行式 REPL 与退出码

### 5.1 参数表

| 参数 | 行为 |
| ---- | ---- |
| `--vault PATH` | 指定库文件（最高优先级，展开 `~`） |
| `VAULT_PATH`（环境变量） | 未传 `--vault` 时使用 |
| 默认 | `~/.vault`（`Path.home() / ".vault"`） |
| `--migrate` | 显式迁移 v1→v2；优先于 `--cli`/`--tui`，始终普通终端交互，不进 TUI |
| `--lang {zh,en}` | 启动阶段语言覆盖 |
| `--cli` | 强制行式 REPL（不依赖 Textual）；与 `--tui` 互斥 |
| `--tui` | 强制全屏 TUI；要求 stdin/stdout 均为 TTY，否则 exit 2；缺 Textual exit 1 |
| `--keymap {standard,vim}` | 本次启动初始 TUI 键位；不传读 `ui.json`，默认 standard；`--cli` 忽略 |
| `--theme NAME` | 本次启动初始 TUI 主题（必须是 Textual 内置有效名称）；非法回退已保存偏好/默认 `textual-dark`；`--cli` 忽略 |
| `--version` | argparse 直接输出 `Privacy Vault {APP_VERSION}` 并退出 |
| `--self-test` | 离线自检，不读写任何库；成功逐行打印并末行 `OK` 返回 0；失败打印 `SELF-TEST FAILED: ...` 返回 1 |
| `--clipboard-clean SECONDS`（隐藏） | 冻结 exe 清理子进程自调用入口，`cli.main` 最前处理；stdin 读 secret，睡后仅当剪贴板仍等于该 secret 时清空；不进入正常启动 |
| `-h` / `--help` | argparse 帮助（含库路径优先级与示例） |

`--self-test` 当前检查项：Python 版本、`cryptography` 版本、AES-256-GCM 加解密往返、`textual` 版本、导入 `privacy_vault.tui.modals` 与 `tui.app.VaultApp`、`available_themes()` 长度为 21 且包含 `textual-dark`。

### 5.2 行式 REPL（`--cli` / 非 TTY / 缺 Textual 回退）

`cli.COMMANDS` 注册 11 项，退出项 `0)` 不在 `COMMANDS` 中由 `_print_menu`/`run_repl` 单独处理：

1. `menu.list_platforms` → 列平台
2. `menu.show_platform` → 查看平台条目
3. `menu.add` → 新增条目
4. `menu.update` → 修改条目（子菜单编辑；行式采用“留空保留、输入 `-` 清空、其他输入替换”的旧语义，username 不允许清空；与 TUI 的 WYSIWYG 表单不同）
5. `menu.delete` → 删除条目
6. `menu.get` → 获取密钥（打印到终端 / 复制到剪贴板 / 返回）
7. `menu.search` → 搜索
8. `menu.rename_platform` → 重命名/删除平台
9. `menu.change_pwd` → 修改主密码
10. `menu.io` → 导入/导出（JSON/CSV/浏览器 CSV；预览 + `yes` 确认 + 冲突策略）
11. `menu.lang` → 切换语言并保存到库内 `lang`

`IO.read_menu_choice()` 行为：
- POSIX 且有 `termios`/`tty`：raw mode 逐字符读取；缓冲区为空时按 `q`/`Q` 立即退出，输入 `1q` 不会误退（响铃忽略）；空回车返回 `""`（调用方重印菜单，不退出）；Ctrl-D（缓冲区空）返回 `"q"` 以便管道 EOF 干净退出；Ctrl-C 返回 `"\x03"` 供两段式中断确认。
- 无 `termios`（Windows）或非 TTY：`_read_menu_choice_line()` 逐行 `readline` 回退；EOF 返回 `"q"`。
- `IO.println` 立即打印且不触碰 `last_msg`；`set_status` 暂存状态、`flush_last_highlighted` 下轮以金色打印一次（仅 TTY 且未设 `NO_COLOR` 时着色）；`paint_kv` key 青色/value 金色。

#### 行式交互约定与菜单细节（从 README 迁入）

- **退出与中断**：输入 `0`、`q`、`quit` 并回车（或缓冲为空时直接按 `q`）才退出并自动保存；主菜单空回车不退出，只重印菜单；原始模式下输入数字后再按 `q` 不会误退（响铃忽略）；管道/重定向 EOF 会干净保存退出；Ctrl+C 第一次警告、第二次才保存退出。
- **打印与颜色**：普通 `println` 只原样打印一次，不写入 `last_msg`，报错/警告/查询结果不会在下一轮被重复打印或误染成成功状态；只有显式 `set_status(...)` 的操作成功反馈会在下一轮菜单上方以金色显示一次；ANSI 颜色仅在 stdout 为 TTY 且未设置 `NO_COLOR` 时启用，重定向时为纯文本，开启时 `paint_kv` 键名青色、值金色。
- **选择器优先级**：平台列表、条目列表与平台序号均从 `1` 开始；条目选择按“完整 `id` 精确匹配 → `id` 前缀（长度 ≥ 4，列表显示 8 位短 id）→ 1-based 纯数字序号（`0` 不会误选）→ `username` 不区分大小写子串”解析，任一步多命中都列候选序号与 id 前缀，不擅自选第一条。
- **`3) 新增条目`**：输入平台名（不存在时询问是否创建；平台名不得含 `/`、`\`、`..`、不以 `.` 开头、最长 64 字符）与账号（不能为空）；密码提示可直接输入，或输入 `gen` 打开生成器；可选字段子菜单回车或 `0` 结束保存：`1=标题 2=网址 3=API_KEY 4=标签（英文逗号分隔） 5=备注 6=自定义字段(key=value) 7=删除自定义字段`。自定义字段按第一个 `=` 分隔，键名去空格非空、不含 `=`、≤ 64 字符，值可包含 `=`；`api_key` 设为空自动从 `fields` 移除；删除字段支持字段名或 1 起始序号。
- **`4) 修改条目`**：选择平台与条目后进入子菜单（回车或 `0` 结束保存）：`1=账号 2=密码 3=标题 4=网址 5=API_KEY 6=标签 7=备注 8=添加/修改自定义字段(key=value) 9=删除自定义字段`。统一语义：**留空（直接回车）= 保留原值**；**输入 `-` = 清空**（字符串清空为 `""`，tags 清空为 `[]`，`api_key` 从 fields 删除）；账号不能为空，输入 `-` 会提示并保留原值；密码项同样支持输入 `gen`。
- **行式密码生成器（`gen`）**：随机源为标准库 `secrets`（CSPRNG）并用 `secrets.SystemRandom().shuffle` 打乱位置；长度直接回车默认 `20`，可输入 `8..128`；字符集三选一（回车默认 `1`）：`1` 小写+大写+数字+标点（四类各至少 1 个）、`2` 小写+大写+数字（无符号）、`3` 纯字母（无数字无符号）。生成后展示候选并询问：`y`/`yes` 采用，`r` 用同参数重新生成，其他任意输入返回手动输入；用于主密码且长度 8–11 位时采用仍会打印强度警告。
- **`6) 获取密钥`**：选条目后子选项 `1) 打印到终端 2) 复制到剪贴板（30 秒后自动清除） 0) 返回`（`0` 或空回车直接返回，不展示秘密）。选 `1` 打印账号、密码与自定义字段并只提示“已打印到屏幕。可按 Ctrl+L 清屏；注意终端滚屏历史仍可能保留记录”，不自动清屏、不触碰剪贴板，也不触发金色高亮。选 `2` 时密码为空则提示未复制；Linux 优先 `xclip -selection clipboard`，否则 `xsel --clipboard --input`，密码经 `subprocess.run(input=bytes)` 的 stdin 传入，绝不进 argv 或 shell；复制成功后启动独立子进程 `python -m privacy_vault.clipboard --clean 30`（非阻塞，stdin 传期望密串），30 秒后仅当剪贴板仍逐字节等于该密码才清空；缺少 `xclip`/`xsel` 或复制失败只提示失败，绝不打印密码兜底；复制成功但清理子进程启动失败时会明确提示需手动清空剪贴板。
- **`7) 搜索`**：对关键字做不区分大小写的子串搜索（非正则、非拼写纠错），范围包含平台名、账号、标题、网址、备注、标签及 `fields` 的所有键和值；空词或无命中只给普通提示，不触发金色高亮。
- **行式导入/导出菜单**：`10) 导入/导出` 子菜单为 `a` 导出 JSON、`b` 导出 CSV、`c` 导入 JSON、`d` 导入 CSV、`f` 从浏览器 CSV 导入。导出默认 `~/vault-export-YYYYMMDD-HHMMSS.json/.csv`，已存在时询问覆盖（仅 `y`/`yes` 才覆盖），写入前给明文警告，JSON/CSV 都走 `atomic_write` 且 0600。CSV 列顺序 `platform, username, password, title, url, tags, notes, fields`，`tags` 用 `;` 分隔，`fields` 列为 JSON 对象字符串；导入时 `fields` 先尝试 `json.loads`（必须得到对象），失败回退旧版 `k=v;k2=v2` 分号格式，`tags` 优先 JSON 数组字符串否则按 `;` 分割。导入统一走“纯暂存解析 → 自动 dry-run 摘要（新增 X / 跳过完全重复 Y / 密码冲突 Z / 非法 W 行）→ 仅当 Z>0 询问一次冲突策略（`1` 跳过冲突默认、非法输入回落跳过；`2` 用导入项覆盖旧密码，保留旧条目 `id`/`created_at`/tags/notes/fields 等仅更新 `password` 与 `updated_at`，同批同三元组多行以最后一条密码为准；`3` 新旧都保留，冲突项分配新 UUID 追加）→ 只有字面量 `yes` 才提交（其他输入/空回车/EOF 均零改动取消）→ 深拷贝应用并单次 `save_vault`，写盘异常回滚内存快照”。若没有新增也没有冲突，提示无新增并直接结束，不询问确认。

### 5.3 退出码速查

| 场景 | 退出码 |
| ---- | ------ |
| 正常退出 / `--migrate` 成功或已是 v2 | `0` |
| `--migrate` 文件不存在 / 用户取消 | `1` |
| `--migrate` 无法识别文件 / 非 v1 / 3 次密码错误 | `2` |
| 普通启动遇到 v1 库（未迁移） | `3` |
| `--migrate` 迁移执行失败（已尝试回滚） | `4` |
| 普通解锁 3 次失败 / 参数互斥（argparse）/ `--tui` 非 TTY / 坏文件 | `2` |
| `--tui` 缺 Textual；入口缺 `cryptography` | `1` |
| `--self-test` 失败 / 创建库确认取消 | `1` |
| TUI 锁屏连续 3 次密码错误 | `2` |

---

## 6. 全屏 TUI（Textual）

### 6.1 布局与响应式

- `MainScreen` 三栏：左平台列表（首项固定“全部 (N)”）、中条目表 + 搜索栏、右详情面板；底部状态栏 + 快捷键提示栏；顶栏摘要/导入/导出/语言/键位/帮助按钮。
- 宽度断点 `breakpoint_for_width(width)`：
  - `>= 100`：`wide` 三栏；
  - `72 <= w < 100`：`narrow` 隐藏右详情栏，`Enter` 弹 `DetailModal`；
  - `< 72`：`tiny` 单栏，隐藏左平台栏，表格带“平台”列，按 `p` 用 `PlatformPickerModal` 切平台。
- 中栏表格不显示密码列、不显示短 id 列；搜索匹配平台/用户名/标题/URL/标签/备注等（不含密码明文）；搜索范围可切 `all` / `current`（`Ctrl+F` 或按钮）。

### 6.2 键位

全局 app 级绑定（`VaultApp.BINDINGS`，`priority=True`）：`Ctrl+Q` 干净退出、`Ctrl+C` 处理器、`F8` 切换键位、`Ctrl+P` 命令面板、`F4` 改主密码、`F9` 锁屏、`F10` 主题选择弹窗、`F5` 导入向导、`F6` 导出弹窗。

`keymaps.py` 的 `SHORTCUTS`（Standard / Vim）：

| 动作 | Standard | Vim |
| ---- | -------- | --- |
| 切换焦点 | `Tab` | `Tab, h/l` |
| 移动 | `↑/↓` | `j/k` |
| 跳转 | `Home/End` | `gg, G` |
| 搜索 | `/` | `/` |
| 搜索范围 | `Ctrl+F` | `Ctrl+F` |
| 临时揭示 | `Space` | `Space` |
| 复制密码 | `c` | `y, c` |
| 复制字段 | `Shift+C` | `Y, C` |
| 详情 | `v` | `v` |
| 平台选择 | `p` | `p` |
| 新增 | `a` | `a` |
| 编辑 | `e, Enter` | `i, e` |
| 删除 | `d` | `dd` |
| 平台管理 | `m` | `m` |
| 密码生成器 | `F2` | `F2` |
| 密码显隐 | `F3` | `F3` |
| 改主密码 | `F4` | `F4` |
| 锁屏 | `F9` | `F9` |
| 导入 / 导出 | `F5` / `F6` | `F5` / `F6` |
| 语言 / 键位 / 主题 | `F7` / `F8` / `F10` | `F7` / `F8` / `F10` |
| 帮助 / 命令面板 / 退出 | `?` / `Ctrl+P` / `q, Ctrl+Q` | `?` / `Ctrl+P` / `q, Ctrl+Q` |

输入框聚焦时字母键进入输入框，不触发列表快捷动作；命令面板打开时字母只进筛选框。

### 6.3 主题（21 套）与 `ui.json`

- `themes.py`：主题全集来自 `textual.theme.BUILTIN_THEMES`（当前 21 套）；`DEFAULT_THEME = "textual-dark"`；`available_themes()` 顺序：`textual-dark`、`textual-light`、其余非 `ansi-*` 字母序、最后 `ansi-dark`/`ansi-light`。
- `theme.py` 的 `TUI_CSS` 为内联字符串 CSS，所有颜色走 Textual 主题变量，无硬编码主题 hex。
- `F10`（或 `Ctrl+P` 搜“配色/主题/theme”）打开 `ThemePickerModal`：`ListView#theme-list` 列出全部主题，初始高亮当前主题；`↑/↓` 调 `app.preview_theme()` 实时预览；`Enter`/应用 `dismiss(("ok", key))` 后由 app `apply_theme(key, persist=True)` 持久化；`Esc`/取消回调还原原始主题。**F10 是选择弹窗，不是循环切换**（旧的 `cycle_theme`/`next_theme` 已删除）；弹窗/锁屏打开时 F10 无效（`is_main_active` 为假）。
- 启动主题解析 `load_theme_pref(cli_override)`：有效 `--theme` > `ui.json["theme"]`（必须有效）> `textual-dark`。
- `prefs.py` 路径优先级：
  1. `XDG_CONFIG_HOME/privacy-vault/ui.json`（若设置；全平台优先，便于测试隔离）
  2. Windows：`%APPDATA%/privacy-vault/ui.json`，否则 `~/AppData/Roaming/privacy-vault/ui.json`
  3. 其他：`~/.config/privacy-vault/ui.json`
- `load_ui_prefs()` 缺失/坏 JSON 返回 `{}`；`set_ui_pref(key, value)` 合并已有 key 后 `atomic_write`（POSIX 0600，Windows 默认 ACL）；写失败吞掉 OSError 不影响 UI；只存 `keymap` 与 `theme`，绝不写密码/密钥。

### 6.4 主要功能与交互约束

- **解锁/建库**在进入全屏 TUI 前的普通终端用 `getpass` 完成；TUI 在备用屏幕运行，退出恢复终端后打印 `EXIT_BANNER`。
- **条目表单 `EntryFormModal`**：WYSIWYG 所见即所得；修改时输入内容即替换旧值，空字符串即清空，不再使用旧的“留空保留/`-` 清空”行式语义；密码框 `password=True`，`F3` 或按钮临时明文，失焦自动恢复掩码；自定义字段为可增删行列，`validate_field_key` / `normalize_fields_rows` / `validate_fields_dict` 校验；输入框提交/按钮都可保存。
- **密码生成器 `GeneratorModal`（F2）**：长度 8–128（默认 20）；三种模式：全字符集（大小写字母+数字+符号）/ 字母数字 / 纯字母；`secrets` 生成、保证所选模式要求的字符类别各至少 1 个、`SystemRandom().shuffle` 打乱；支持重新生成、采用回填；TUI 中 `F2` 打开，行式输入密码时输入 `gen` 调用同一生成逻辑。
- **掩码与揭示**：详情面板中 `password` 与全部 `fields` 值固定显示 8 个圆点 `••••••••`（不暴露长度）；`username/title/url/tags/notes/id/updated_at` 明文显示；`Space` 切换当前字段揭示；切换条目/平台、打开任意弹窗、`F9` 锁屏、窗口失焦/恢复都会立即 `remask_all()`；TUI 内不提供“打印密码到终端”。
- **剪贴板**：复制密码/字段后启动 30 秒清理子进程（`CLIPBOARD_CLEAR_SECONDS=30`），应用内 1 秒计时器更新剩余秒数状态；清理只在剪贴板仍等于刚复制的 secret 时清空，不覆盖用户后来复制的内容；Linux 无 `xclip`/`xsel` 时提示不可用，不会打印密码兜底。
- **改主密码 `ChangeMasterModal`（F4）**：后台线程执行 Scrypt + 抖动；`_busy` 防重复点击；验证旧密码 + 新密码确认；保存失败回滚内存 key/salt；完成后刷新状态。
- **平台管理 `PlatformManageModal`（m）**：重命名（冲突/非法名内联报错）与删除（二次确认，显示将删除条目数）。
- **导入向导 `ImportWizardModal`（F5）**：选择 JSON / 库 CSV / 浏览器 CSV 与路径（Tab 路径补全 `complete_path_input`，支持 `~` 展开与公共前缀补全）；后台线程解析暂存 → 汇总（新增/重复/冲突/非法计数）+ 前 50 条只读预览（**无密码列**）→ 单选冲突策略 → 按钮或 `Ctrl+Y` 确认导入；导入中再次检测外部修改冲突。
- **导出弹窗 `ExportWizardModal`（F6）**：格式 JSON / CSV；默认路径 `~/vault-export-YYYYMMDD-HHMMSS.<ext>`；必须勾选“已知导出为明文”风险确认；目标已存在需覆盖确认；禁止覆盖当前 vault 文件自身；`atomic_write` 0600 写入。
- **锁屏 `LockScreen`（F9）**：不透明遮罩；`Esc`/`q`/`Ctrl+C` 均不能绕过解锁（`LockScreen.handle_ctrl_c` 空操作）；`Ctrl+Q` 仍可退出；后台线程用 Scrypt 验证主密码 + 失败抖动；连续 3 次失败退出码 `2`；成功恢复主界面并 `remask_all()`。**仅手动锁屏，无空闲自动锁定**。
- **命令面板 `CommandPaletteModal`（Ctrl+P）**：`app.get_palette_commands()` 返回 `(cmd_id, 本地化标签, 中英关键词)`；按输入子串过滤；可执行条目增删改、平台管理、改密、锁屏、导入导出、详情、搜索/范围/揭示/复制、平台选择、语言、键位、主题、帮助、退出。
- **外部修改 `ExternalConflictModal`**：`reload` 用内存 key 重新加载磁盘内容；`overwrite` 忽略外部修改强制保存（`force=True`）；`cancel` 放弃。
- **定时器**：`set_interval(1.0, _tick_second)` 更新剪贴板倒计时；`set_interval(5.0, _poll_external)` 轮询外部修改。`UI_PHASE = 4` 用于命令面板/快捷键元数据阶段控制。

---

## 7. 导入/导出、密码生成器与剪贴板细节

### 7.1 导入导出（`importers.py` / `service.py`）

- **库导出 JSON**：`vault.to_json()` 原样（含 `lang` + `platforms`）；**库导出 CSV** 列固定：
  `platform, username, password, title, url, tags, notes, fields`
  - `tags` 用 `;` 连接；
  - `fields` 为 JSON 对象字符串；解析时兼容 JSON 数组 tags 或分号 tags。
  - 导出文件明文但原子写 0600；`export_file(..., overwrite=False)` 默认拒绝覆盖，除非显式 overwrite。
- **库导入 JSON**：接受根为 `{"platforms": {...}}` 或直接平台映射对象；逐条校验平台名合法与条目为 dict，不合法计入 `skipped_invalid`。
- **冲突/去重键**：`(platform.lower(), username, url)` 为三元组：
  - 已存在完全相同三元组且密码也相同 → 重复，跳过（`plan.dup_count`）；
  - 三元组相同但密码不同 → `plan.conflicts`；
  - 三元组不存在 → `plan.new_items`；
  - 无效行 → `skipped_invalid`。
- **冲突策略**（`conflict_mode`）：
  - `skip`（默认）：冲突条目跳过不导入，保留库中原条目（`new_items` 仍新增；完全重复项已先归入 `dup_count`）。
  - `overwrite`：对冲突三元组，按平台遍历找到库中同三元组旧条目，把旧条目的 `password` 更新为导入密码、`updated_at` 刷新为当前时间；**其他字段不变**；同一批导入中同三元组出现多行时以最后一行密码为准；不新增冲突条目；返回值 `updated` 计实际被更新的库条目数。
  - `keep`：保留库中原条目，同时把每个冲突导入条目作为新条目追加到对应平台（`added` 计入）；同一批冲突行不合并。
  - 非法 `conflict_mode` 在交互层默认回退安全策略 `skip`（测试覆盖）。
- **原子性**：`apply_import_plan` 在 `copy.deepcopy(vault.data)` 上应用，成功后单次 `save_vault`；任何失败恢复内存原始 data 并抛错。
- **浏览器 CSV**：`_detect_browser_csv` 只读表头判断：
  - 必需列：`url, username, password`（大小写不敏感）；
  - 有 `name` 列 → `chrome/edge`，无 → `firefox`；
  - 每条按 URL host 推导平台名（`_platform_name_from_url`），`notes = "imported from <browser>"`，title 取 `name`（如存在），空 url/username 或非法平台名计入 skipped；
  - 不匹配表头抛 `UnknownBrowserCsvError`（service 层转 `ServiceError("service.browser_unknown")`）。
- **暂存隔离**：解析/预览阶段绝不修改 `vault.data`；TUI 预览表不含密码列；行式导入需 `yes` 确认（`run_staged_import`）。
- **浏览器导出步骤（从 README 迁入）**：
  - Firefox：地址栏输入 `about:logins` → 右上角 `⋯` → “导出登录信息…”；
  - Chrome：地址栏输入 `chrome://settings/passwords` → 右上角 `⋯` → “导出密码…”；
  - Edge：地址栏输入 `edge://settings/passwords` → 右上角 `⋯` → “导出密码…”。
  - 程序不会直接读取浏览器加密内部数据库（`logins.json` / `Login Data`），也不处理 DPAPI / NSS 密钥；浏览器导出的 CSV 本身是明文，导入完成后应妥善删除或安全擦除。

### 7.2 密码生成器（`passwords.py`）

- 仅用标准库 `secrets`（`secrets.choice` + `SystemRandom().shuffle`）。
- `generate_password(length, mode)`：长度 8–128，默认 20；至少保证所选模式每类字符出现 1 次（模式全集含大写/小写/数字/符号）；`ask_password_with_generator` 为行式输入密码提供 `gen` 流程。

### 7.3 剪贴板（`clipboard.py`）

- POSIX：优先 `xclip -selection clipboard`，否则 `xsel --clipboard --input/--output`；密码只经 `subprocess.run(input=secret)` 的 stdin 传递，绝不出现在 argv 或 shell 字符串；`has_clipboard_tool()` 检查两者可用，Windows 恒为真（内置 Win32 后端）。
- Windows：`ctypes` 直接调用 `user32`/`kernel32`：`OpenClipboard` 最多重试 10 次（每次间隔 0.02s，避免其它程序短暂占用）、`GlobalAlloc(GMEM_MOVEABLE)` + `CF_UNICODETEXT`、`EmptyClipboard`、`SetClipboardData`；读取时 `IsClipboardFormatAvailable` + `GlobalLock` + `wstring_at` 转 UTF-8。
- 30 秒条件清理 `schedule_clipboard_clear(expected, seconds=30)`：启动独立进程并通过 stdin 传入 expected：
  - 非冻结：`python -m privacy_vault.clipboard --clean 30`，`PYTHONPATH` 指向项目根；POSIX `start_new_session=True`；
  - 冻结 exe（`sys.frozen`）：`<当前 exe> --clipboard-clean 30`，Windows 加 `CREATE_NO_WINDOW` 避免闪黑框；
  - 子进程睡后调用 `clear_clipboard_if_unchanged(expected)`：仅当剪贴板当前内容与 expected 字节完全相等时写入空串。
- 测试全部 mock `subprocess` 与 Win32 包装函数，不触碰真实剪贴板。

---

## 8. i18n 与配置文件

- `i18n.py`：`STRINGS` 为 `en` / `zh` 两套 dict；`t(key, lang="en", **fmt)` 缺失 key 时回退英文、再回退 key 本身；`fmt` 格式化失败时返回未格式化模板。
- 文案键必须中英两表同时存在；`tests/test_tui_app.py` / 相关测试会扫描 `privacy_vault/tui/*.py` 中的 `tui.*` 字面量并校验键集合一致，同时校验菜单标签完整性/唯一性。
- 启动语言检测 `detect_startup_lang(cli_lang=None, environ=None)`：CLI 合法值 > `LC_ALL` > `LC_MESSAGES` > `LANG`；以 `zh` 开头为中文；其他非空且非 `C`/`POSIX` 为英文；默认英文。
- 库内 `vault.lang` 解锁后覆盖启动语言；`F7`/菜单 11 切换后随库保存（参与加密 JSON）。
- `ui.json` 只存 `{"keymap": "standard|vim", "theme": "<valid textual theme>"}`；合并读写，POSIX 0600；不存秘密；写失败静默。
- 库文件（`.vault`）本身是唯一凭据数据载体；无其他数据目录/数据库/缓存；`ui.json` 仅便利偏好，删掉只丢键位/主题选择。

---

## 9. 测试体系

### 9.1 运行方式与约定

```sh
.venv/bin/python -m unittest discover -s tests -v
# 兼容聚合入口：
.venv/bin/python tests/test_vault.py
```

- 全量 **195 个测试方法**（12 个 `tests/test_*.py`），按文件：
  - `test_vault.py` 30、`test_cli_commands.py` 28、`test_crypto_format.py` 26、`test_migration.py` 20、`test_service.py` 18、`test_tui_app.py` 15、`test_windows_support.py` 14、`test_import_export.py` 10、`test_passwords_and_fields.py` 10、`test_tui_forms.py` 9、`test_themes.py` 8、`test_tui_io.py` 7。
- 全部只用系统临时目录生成合成库；不读写真实 `.vault`；剪贴板 mock；TUI 用 `app.run_test()` 无头驱动（`TuiTestBase` 封装 `wait_until`/settle 辅助），不需要桌面窗口，`XDG_CONFIG_HOME` 隔离到临时目录。
- POSIX `termios` 原始模式测试在 Windows 上 `@unittest.skipIf(os.name == "nt", ...)`（`tests/test_cli_commands.py:344`），所以 Windows CI 显示 `Ran 195 tests` 且有 1 skipped。
- 本地 Windows 风格编码回归可跑：`PYTHONIOENCODING=cp1252 PYTHONUTF8=0 .venv/bin/python -m unittest discover -s tests`（历史上曾借此复现并修复 7 个 `UnicodeEncodeError`）。

### 9.2 测试覆盖重点

- **crypto/format**：OpenSSL ECB 校验 FIPS-197 AES-256 向量；独立实现 NIST SP 800-38D 参考 GCM 与 `AESGCM` 多组明文/AAD 对拍；固定 v2 测试向量；v1 金标准密文由 `legacy_v1` 解密且标准 `AESGCM` 解不开；`legacy_v1` 无 `encrypt` 方法；头部越界/截断/篡改（magic/version/kdf/N/r/p/salt/nonce/aad/tag）全部拒绝；Scrypt 与 `hashlib.scrypt` 一致；0600 权限断言。
- **migration**：v1 金标准、密码错误 3 次退出、非 `yes` 取消零改动且无备份、备份 0600 且被 `git check-ignore` 命中、磁盘重读失败/写盘异常自动回滚为原 v1 字节、普通打开 v1 返回 3 且不调用 `getpass`、已是 v2 幂等、文件缺失/坏文件退出码。
- **import/export**：dry-run 不污染内存（立即保存也不泄漏暂存）；三种冲突模式；JSON/CSV `fields` 序列化；导出 0600 与覆盖确认；浏览器 CSV 解析与平台推导。
- **cli/repl**：条目选择器优先级/候选/歧义；行式清空语义；剪贴板 mock 调用参数；`IO` 的 `last_msg`/颜色/NO_COLOR；REPL 空回车不退出、`q`/EOF；启动语言/路径优先级/`--cli`↔`--tui` 互斥/`--version`/`--self-test`。
- **service**：字段校验、CRUD、搜索、改主密码（旧密码失效/新密码可解密）、导入导出、`VaultSession` 外部修改阻断与回滚、`reload_from_disk`。
- **TUI 无头**：三栏/窄屏/中屏切换、Standard/Vim 键位、输入框聚焦不误触快捷键、固定 8 圆点掩码与自动收回、剪贴板不 leak 到屏幕、搜索不含密码、命令面板过滤不触发列表键、外改三选、F9 锁屏不可绕过 + 3 次失败退出 2、改密后台 `_busy` 与错误显示、导入预览无密码列/Ctrl+Y/Tab 补全、导出强制勾选与禁止覆盖当前库自身、`PlainStatic/PlainLabel` markup 安全、弹窗尺寸边界、主题 21 套清单 + F10 选择弹窗 + 预览/取消/应用 + `--theme` 透传。
- **Windows 支持**：`_win_set_text`/`_win_get_text` 等 Win32 API mock 分发、冻结态 cleaner 命令 `[sys.executable, "--clipboard-clean", ...]` 与 `CREATE_NO_WINDOW`、`%APPDATA%` 配置路径、`XDG_CONFIG_HOME` 优先、cp1252→utf8 stdio reconfigure、无 `termios` 菜单降级、`PackagingAssetTests` 校验 ICO 多尺寸（16/24/32/48/64/128/256，检查 16/32/48/256 子集存在）、`version_info.txt` 与 `APP_VERSION` 同步、spec 引用图标/版本资源、`requirements-build.txt` 钉版本格式。

### 9.3 测试编写注意事项（Windows CI 踩坑）

- 修改 TUI 异步测试时，等待条件要等待“状态真的发生变化”，不能只等 `_busy is False`（初始就是 False，事件未派发时立即通过会产生竞态）；例如等 `_busy is False and bool(str(error.render()).strip())`，或等待 `app.screen is <目标主屏>` 且导出文件内容变化满足 timeout。
- 测试 `Path.home()` 环境变量覆盖时，Windows 需要保留 `USERPROFILE`（以及 `HOMEDRIVE`/`HOMEPATH`/`SYSTEMROOT` 等）否则 `Path.home()` 抛 `RuntimeError("Could not determine home directory.")`。
- 测试/CLI 打印中文在 Windows 重定向输出会默认 cp1252；除生产代码 `_configure_std_streams()` 外，测试模块顶部也会 reconfigure 测试进程 stdout/stderr 为 UTF-8。
- 导出/改密等带后台线程或多模态弹窗的 TUI 测试注意等待目标文件内容变化、弹窗栈顶恢复后再断言，避免在确认弹窗尚未关闭时提前通过。

---

## 10. Windows 单文件 EXE 打包

### 10.1 文件与版本

- `packaging/privacy-vault.spec`：PyInstaller 单文件配置。
  - `ROOT = Path(SPECPATH).resolve().parent`（`SPECPATH` 是 spec 所在 `packaging` 目录，`.parent` 为仓库根）。
  - 入口 `ROOT / "vault.py"`，`pathex=[str(ROOT)]`。
  - `hiddenimports = collect_submodules("privacy_vault") + collect_submodules("textual") + collect_submodules("cryptography")`。
  - `datas = collect_data_files("textual")`。
  - `excludes = ["tkinter", "pytest", "unittest"]`。
  - `EXE(pyz, a.scripts, a.binaries, a.datas, [], name="PrivacyVault", debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=True, disable_windowed_traceback=False, argv_emulation=False, target_arch=None, codesign_identity=None, entitlements_file=None, icon=str(ICON_PATH), **exe_options)`。
  - 仅 `sys.platform == "win32"` 时 `exe_options["version"] = str(VERSION_FILE)`（Linux 本地也可用同一 spec 构建验证，但不含 Windows 版本资源）。
  - `console=True` 必须保留（TUI 需要真实控制台，不能 `--windowed`/`--noconsole`）。
- `packaging/privacy-vault.ico`：多尺寸 16/24/32/48/64/128/256；`icon.png` 512px 源图。
- `packaging/version_info.txt`：VSVersionInfo：
  - CompanyName `Privacy Vault contributors`；FileDescription `Privacy Vault - local encrypted credential vault`；FileVersion / ProductVersion `1.2.1`（`filevers`/`prodvers` `(1,2,1,0)`）；InternalName `PrivacyVault`；OriginalFilename `PrivacyVault.exe`；ProductName `Privacy Vault`；LegalCopyright `MIT License`。
  - **必须与 `privacy_vault/constants.py` 的 `APP_VERSION` 保持同步**；`tests/test_windows_support.py::PackagingAssetTests` 会强制校验一致。
- 当前 `APP_VERSION = "1.2.1"`。
- 已知限制：单文件冷启动需解压到临时目录（慢约 1–3 秒）；未签名 exe 可能触发 Windows SmartScreen；需在 Windows Terminal 或新版 conhost 运行全部功能。

### 10.2 构建与本地产物

```powershell
python -m pip install -r requirements.txt -r requirements-build.txt
pyinstaller packaging/privacy-vault.spec --noconfirm --distpath dist --workpath build
# 产物：dist\PrivacyVault.exe（Windows 单文件控制台程序）
```

冻结态特殊行为：
- 剪贴板清理子进程：`sys.frozen` 时启动 `[sys.executable, "--clipboard-clean", str(seconds)]`，`cli.main()` 最前处理该隐藏参数。
- 不依赖外部 Python 环境；`--self-test` 用于验证 cryptography + Textual + 21 主题已正确打入 exe。

---

## 11. GitHub Actions / CI/CD 详解

### 11.1 工作流位置与触发

文件：`.github/workflows/windows-build.yml`，`name: Build Windows EXE`。

```yaml
on:
  push:
    branches: [main]
    tags: ["v*"]
  pull_request:
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true
```

关键含义：
- **PR**：跑 `build-windows`，不发布 Release。
- **push 到 `main`**：跑 `build-windows`，成功后 `release` job 按 `APP_VERSION` 自动打 tag/发 Release（不存在该版本 Release 时；已存在则跳过，不重复发版）。
- **push `v*` tag**：跑 `build-windows`，成功后 `release` job 校验 tag 名必须等于 `v${APP_VERSION}`，不等则 `Resolve release version` 步骤报错退出 1；相等则发布（若 Release 已存在，`softprops/action-gh-release@v3` 行为未在仓库逻辑中额外处理，发版前应确认不存在同 tag Release）。
- **手动 `workflow_dispatch`**：仅在 `main` 分支或 tag 上满足 release job `if` 时才可能发布；在任意分支手动触发通常只构建（若在 main 上则会触发自动发布逻辑）。
- **并发**：同一 `workflow + ref` 的新运行会取消进行中的旧运行（`cancel-in-progress: true`）；对 `main` 连续推送时，前一次运行可能被取消。
- **权限最小化**：工作流顶层 `contents: read`；只有 `release` job 提升为 `contents: write`。

### 11.2 job：`build-windows`

`runs-on: windows-latest`。步骤按顺序：

1. **Checkout**：`actions/checkout@v7`。
2. **Set up Python 3.12**：`actions/setup-python@v7`，`python-version: "3.12"`，`cache: pip`，`cache-dependency-path: requirements.txt` + `requirements-build.txt`。
3. **Install dependencies**：
   ```powershell
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt -r requirements-build.txt
   ```
4. **Run test suite (Windows)**：
   ```powershell
   python -m unittest discover -s tests -v
   ```
5. **Build single-file exe (console + full TUI)**：
   ```powershell
   pyinstaller packaging/privacy-vault.spec --noconfirm --distpath dist --workpath build
   ```
6. **Smoke test exe**（`shell: pwsh`）依次运行并检查 `$LASTEXITCODE -ne 0` 则 `throw`：
   - `.\dist\PrivacyVault.exe --version`
   - `.\dist\PrivacyVault.exe --help`
   - `.\dist\PrivacyVault.exe --self-test`
7. **Generate SHA256 checksum**（`shell: pwsh`）：
   ```powershell
   $hash = (Get-FileHash .\dist\PrivacyVault.exe -Algorithm SHA256).Hash.ToLowerInvariant()
   "$hash  PrivacyVault.exe" | Set-Content -Path .\dist\SHA256SUMS.txt -Encoding ascii
   Get-Content .\dist\SHA256SUMS.txt
   ```
   格式：`<64位小写 sha256><两个空格>PrivacyVault.exe`，文件 ASCII、单行。
8. **Upload exe artifact**：`actions/upload-artifact@v7`
   - `name: PrivacyVault-windows-x64`
   - `path: dist/PrivacyVault.exe` + `dist/SHA256SUMS.txt`
   - `if-no-files-found: error`

### 11.3 job：`release`

```yaml
if: github.ref == 'refs/heads/main' || (github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v'))
needs: build-windows
runs-on: ubuntu-latest
permissions:
  contents: write
```

步骤：

1. **Checkout**：`actions/checkout@v7`。
2. **Resolve release version**（`id: meta`，`env: GH_TOKEN: ${{ github.token }}`，bash `set -euo pipefail`）：
   - 从 `privacy_vault/constants.py` 抠 `APP_VERSION`：
     ```bash
     APP_VER=$(sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' privacy_vault/constants.py | head -n1)
     ```
     为空则 `::error::APP_VERSION not found...` 并 `exit 1`。
   - 若 `GITHUB_REF` 匹配 `refs/tags/v*`：
     - `TAG="${GITHUB_REF#refs/tags/}"`；
     - 校验 `TAG == "v$APP_VER"`，否则 `::error::Tag $TAG does not match APP_VERSION=v$APP_VER` 并 `exit 1`；
     - `SHOULD_RELEASE=true`（不检查 Release 是否已存在）。
   - 否则（`main` 分支 push 等）：
     - `TAG="v$APP_VER"`；
     - 调 `gh release view "$TAG" --repo "$GITHUB_REPOSITORY"` 判断是否已存在；
       - 存在：打印 `Release $TAG already exists; skipping automatic release.`，`SHOULD_RELEASE=false`；
       - 不存在：打印将在 `$GITHUB_SHA` 创建，`SHOULD_RELEASE=true`。
   - 写入 `$GITHUB_OUTPUT`：`tag`、`app_version`、`should_release`。
3. **Download exe artifact**（`if: steps.meta.outputs.should_release == 'true'`）：
   - `actions/download-artifact@v8`，`name: PrivacyVault-windows-x64`，`path: dist`。
4. **Create GitHub Release (auto tag on main / version tag)**（同 `if`）：
   - `softprops/action-gh-release@v3`
   - `tag_name: ${{ steps.meta.outputs.tag }}`
   - `target_commitish: ${{ github.sha }}`
   - `generate_release_notes: true`（GitHub 自动生成 Release Notes）
   - `files: dist/PrivacyVault.exe` + `dist/SHA256SUMS.txt`

> 说明：`main` 自动发布创建的 tag 是轻量 tag，指向触发工作流的 `github.sha`；Release 附件即本次构建上传的 `PrivacyVault-windows-x64` artifact 中的两个文件。

### 11.4 版本与发版规则（维护者操作）

1. 修改 `privacy_vault/constants.py`：`APP_VERSION = "X.Y.Z"`。
2. 同步修改 `packaging/version_info.txt` 的 `FileVersion`、`ProductVersion` 以及 `filevers`/`prodvers` 元组。
3. 确认 `hiddenimports`/打包资源与测试通过（`PackagingAssetTests` 会拦截版本/图标/依赖不一致）。
4. 提交合并到 `main`。成功构建后 `release` job 读取 `APP_VERSION`：
   - 若 `vX.Y.Z` Release 不存在 → 自动在合并提交创建 tag 并发布 Release；
   - 若已存在 → 跳过发布（所以发新版本必须提升 `APP_VERSION`）。
5. 手动打 tag 发布仍可用：`git tag vX.Y.Z && git push origin vX.Y.Z`，但 tag 必须与 `APP_VERSION` 一致，否则 release job 失败。
6. PR 触发的 CI 只测试+构建+上传 artifact，不发布 Release（`release` job 的 `if` 不满足）。

### 11.5 已核实的线上历史（截至 2026-12-31）

- `v1.0.0`：tag 指向 `00fcda2`；Release 附件仅 `PrivacyVault.exe`。
- `v1.1.0`：tag 指向 `4c050a3`（PR #3 合并提交）；Release 附件 `PrivacyVault.exe` + `SHA256SUMS.txt`。
- `v1.2.0`：tag 指向 `f801a05`（PR #4 合并提交）；`main` push 触发的 run `52785040293` 成功；由新增的自动 release job 创建 Release，附件 `PrivacyVault.exe` + `SHA256SUMS.txt`。
- PR #3（`feat/theme-picker-ci-hardening`）已合并；PR #4（`ci/auto-release-on-main`，自动发布工作流 + `APP_VERSION`/`version_info` 升至 1.2.0 + README 更新）已合并。
- 后续改动（README 精简、把威胁模型/行式操作细节/开发说明迁入本文档、`APP_VERSION` 与 `version_info.txt` 升至 `1.2.1`）以 PR 提交审核；合并到 `main` 且构建成功后，自动 release job 会创建 `v1.2.1`（合并前不存在该 tag/Release）。本次只改文档与版本号，不改变库格式（`VERSION=2`）与 CLI 行为。
- CI 动作版本当前使用 major tag（`actions/checkout@v7`、`actions/setup-python@v7`、`actions/upload-artifact@v7`、`actions/download-artifact@v8`、`softprops/action-gh-release@v3`），非 commit SHA 锁定。

### 11.6 CI 的边界（明确未做的事）

- 只跑 `windows-latest` + Python `3.12`；没有 Linux/macOS/Windows 多版本矩阵，没有 Python 3.10/3.14 CI job（README 声称本地开发测试覆盖 3.12/3.14，但 CI 不验证）。
- 没有 lint/typecheck/coverage job；没有代码签名（exe 未签名）；没有依赖自动升级（Dependabot 等）。
- 没有缓存 PyInstaller 构建产物（只有 pip 缓存）；没有自定义通知/webhook。
- 工作流不读取任何 secrets：`release` job 使用默认 `GITHUB_TOKEN`（`${{ github.token }}`）配合 job 级 `contents: write` 调 `gh release view` 与 `softprops/action-gh-release`。

---

## 12. 已知限制与常见坑（给下一位 LLM / 维护者）

1. **绝不读取 `.vault` / `*.vault`**：即使为了调试也不要 `cat`/`hexdump`/`git add`；任何检查用临时目录合成库。
2. **两个版本号别混淆**：`APP_VERSION`（程序版本，当前 `1.2.1`，驱动 exe 资源与自动 Release tag）≠ `VERSION`（库文件格式版本，`2`，magic `VLT1` + version byte 2）。改 `APP_VERSION` 必须同步 `packaging/version_info.txt`，否则测试失败。
3. **TUI 与 REPL 分层**：新增业务逻辑放 `service.py`（纯同步、无 input/print/Textual），不要在 `service.py` 导入 Textual 或打印；CLI 与 TUI 共用。`ServiceError` 用本地化 code，界面调用 `.message(lang)`。
4. **i18n 键完整性**：任何新 `tui.*` / 菜单文案必须同时加中英两套；若新增 TUI 代码里的 `t("...")` 字面量，测试会扫描并校验键集合一致；改 `i18n.py` 后跑全量测试。
5. **TUI 异步/后台线程**：改密、锁屏验证、导入解析在后台线程；测试等待要检查真实结果/弹窗栈顶状态，不能只等 `_busy` 初值。改主密码/锁屏的失败抖动必须保留。
6. **TUI 掩码与安全显示**：新字段展示必须走 `DetailPanelView` 并自动掩码；不要在表格/搜索/预览中显示密码；所有用户输入文本用 `PlainStatic`/`PlainLabel`，不要用会自动解析 Rich markup 的组件。
7. **主题**：`F10` 打开 `ThemePickerModal` 选择列表，支持实时预览、Enter 持久化、Esc 还原；不要再加循环切换逻辑。`themes.py` 的列表来自 Textual `BUILTIN_THEMES`，不要硬编码 21 个主题名。
8. **`ui.json` 位置**：测试通过 `XDG_CONFIG_HOME` 隔离；Windows 实际路径 `%APPDATA%\privacy-vault\ui.json`；只存 `keymap`/`theme`，合并写入，写失败静默，绝不放秘密。
9. **原子写/权限**：所有库与导出写操作必须走 `atomic_write`（0600 + fsync + replace）；Windows 下 `os.fchmod` 调用有 guard，不要去掉。
10. **解锁失败与密码校验**：`load_vault` 失败返回 `None` 且抖动 1.5–2.5s；v1 必须走显式 `--migrate`；普通打开 v1 必须在询问密码前返回 `3`。改密失败需回滚内存 `_key/_salt`。
11. **`VaultSession.run_write` 外改检测**：先检查外改再执行 mutator；失败回滚 `data/lang/_key/_salt/_kdf_*`；绕过外改必须显式 `force=True`（仅冲突弹窗用户选择覆盖时）；`reload_from_disk` 校验 salt 后用内存 key 加载，不重新问密码。
12. **剪贴板**：Linux 密码只经 stdin；30 秒清理子进程只是“仍等于原值才清空”；冻结 exe 依赖隐藏 `--clipboard-clean`，改 `cli.main()` 最前处理顺序时不要破坏它；测试必须继续 mock，不碰真实剪贴板。
13. **Windows 兼容**：无 `termios` 时 `read_menu_choice` 逐行回退；stdout/stderr 非 UTF-8 时 `_configure_std_streams()` 必须保留；测试 `Path.home()` 需保留 `USERPROFILE` 等环境；控制台 exe 必须 `console=True`。
14. **CI 改动**：若改 `.github/workflows/windows-build.yml`，保持顶层 `contents: read` 与 release job `contents: write` 的最小权限；PR 不应触发 Release；`main` 构建失败不能发布（`needs: build-windows`）；改动自动发布逻辑时同时检查手动 `v*` tag 的版本校验分支；修改 `packaging/privacy-vault.spec` 时同步 `PackagingAssetTests` 的断言。
15. **测试数量**：新增测试后同步更新本文档第 0 节与第 9 节的 195 计数（如果改动测试文件）；运行全量 `unittest discover` 验证。

### 12.1 威胁模型与已知限制（从 README 迁入）

**能防御什么**：在以下条件成立时，保护静态落盘的密码库不被他人直接读取：

- 库文件及备份文件权限保持 `0600`，存放介质未在锁屏/关机状态下被攻破；
- 主密码足够强（程序为兼容性允许 2 位硬下限，但短密码在暴力破解面前非常脆弱，程序有明确警告）；
- 解锁时刻操作系统、Python 解释器与终端未被恶意软件控制（无键盘记录器、无读取进程内存的恶意进程）。

**不能防御什么（必须明确知悉）**：

1. **操作系统已被入侵 / 键盘记录 / 内存读取**：解锁后密钥与条目明文存在于本进程内存中；键盘记录器可直接记录主密码。受 Python 语言限制，字符串 `str` 不可变且可能被 intern 或复制，锁屏、掩码与切界面只能清除界面控件中的显示引用、收回临时揭示，**无法在物理内存上可靠清零（zeroize）所有历史字节**；只有操作系统与解释器不被攻破时才有意义。
2. **终端滚屏与终端录制**：TUI 模式不会把任何密码打印到终端，使用 Textual 备用屏幕，退出后原终端缓冲区不留密码（但预览/编辑表单内若手动临时揭示或明文编辑密码框，同机窥屏/录屏仍可见）。只有 `--cli` 模式选择“打印到终端”时，密码才会留在终端模拟器的回滚缓冲区（scrollback）里，甚至可能落入 `tmux`/`screen` 日志、终端录制或远程会话记录；`Ctrl+L` 只清理可视屏幕，不一定清除滚屏历史。
3. **X11 剪贴板共享窗口**：X11 下剪贴板内容对其他运行中的 X11 客户端可读；虽然复制后有 30 秒条件自动清除，但 30 秒内任何同机 X11 程序理论上都能读到该密码，且自动清除只在剪贴板内容未被覆盖时执行。请勿在粘贴到目标密码框之前复制其他内容。
4. **明文导出文件**：JSON / CSV 导出（无论 TUI 强制勾选知情后导出还是 `--cli` 导出）与浏览器导出的 CSV 都是明文（虽然文件权限加固为 `0600`）。用完请及时安全删除，切勿同步到公共云盘或提交到 Git。
5. **忘记主密码不可恢复**：本工具没有任何后门或找回机制。请像保管 SSH 私钥一样保管 `.vault` 密文备份，并把主密码记在可靠的离线位置。
6. **手动锁屏与自动锁定边界**：支持 `F9` 手动锁屏（需重输主密码解锁，连续错 3 次退出码 `2`），但锁屏不会销毁内存中的解密密钥，只遮挡界面与收回临时揭示；本工具不提供空闲自动锁定（长时间离开请按 `F9` 锁屏或 `Ctrl+Q` 退出），不提供云同步，不生成 TOTP 动态验证码，数据模型未预留相关专用字段。TUI 的 `ui.json` 只保存非秘密的键位名（`standard`/`vim`）与配色主题名（Textual 内置主题名），不含任何秘密信息。

### 12.2 备份建议（从 README 迁入）

- 定期复制 `.vault` 密文到离线加密介质（如加密 U 盘）。`.vault` 本身已是 AEAD 密文，复制密文文件不会暴露明文，但仍建议存放在可信介质上。
- 迁移到 v2 时程序自动生成的 `vault-v1-backup-*.vault` 是原始 v1 密文快照；若未来不再需要回退到 v1，可在确认 v2 数据完好一段时间后自行妥善归档或删除（程序绝不会自动删除它）。

---

## 13. 本地验证命令速查

```sh
# 环境（项目根目录；用系统 Python 创建 venv）
/usr/bin/python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install -r requirements-build.txt   # 仅构建 exe 需要

# 全量测试
.venv/bin/python -m unittest discover -s tests -v

# 离线自检与版本
.venv/bin/python vault.py --version
.venv/bin/python vault.py --self-test

# 指定合成库调试（不要指向真实 .vault！）
.venv/bin/python vault.py --vault /tmp/test-privacy-vault.vault --cli

# Windows 风格编码回归（Linux 上模拟 cp1252 重定向输出）
PYTHONIOENCODING=cp1252 PYTHONUTF8=0 .venv/bin/python -m unittest discover -s tests

# PyInstaller 构建（Linux 上可验证 spec 可构建；正式 exe 由 Windows CI 构建）
.venv/bin/python -m PyInstaller packaging/privacy-vault.spec --noconfirm --distpath dist --workpath build
```

---

## 14. Suggested skills（如果下一位是 Agent 环境中的 LLM）

本仓库当前协作环境中已安装以下可复用技能（按需阅读对应 `SKILL.md`，位于 `~/.agents/skills/`）：

- `handoff`：压缩/交接会话上下文；本文档即其产出的仓库技术交接版本（按用户要求落盘到项目根 `wiki.md`，而非临时目录）。
- `diagnose`：排查 bug / CI 失败时使用。
- `grill-me`：需求或设计不明确时向用户追问澄清。
- `codebase-design` / `improve-codebase-architecture`：做架构梳理或优化时使用。

与项目最相关的权威资料：
1. `README.md`（用户功能、迁移、威胁模型完整说明）
2. 本文档 `wiki.md`（技术栈、架构、打包与 CI/CD 交接）
3. `.github/workflows/windows-build.yml`、`packaging/privacy-vault.spec`、`packaging/version_info.txt`
4. `privacy_vault/constants.py`、`crypto.py`、`storage.py`、`service.py`、`cli.py`、`tui/`、`tests/`
