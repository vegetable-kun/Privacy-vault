# Privacy Vault（Privacy-vault）

一个在本机终端运行的加密密码 / 凭据管理器。
代码结构为 `privacy_vault/` 模块化包 + 薄入口脚本 `vault.py`（同时支持 `python -m privacy_vault`）。

> **依赖说明**：加密与密钥派生使用第三方库 [`cryptography`](https://pypi.org/project/cryptography/)（底层为 OpenSSL），默认全屏界面使用 [`Textual`](https://pypi.org/project/textual/)；不再是零第三方依赖实现。仅使用旧行式界面（`--cli`）或 `--migrate` 时不会加载 Textual。
>
> **仓库卫生红线**：真实密码库（`.vault` 或 `*.vault`）及其迁移备份**绝不应提交进 Git**。`.gitignore` 已默认忽略 `.vault`、`*.vault`、`.vault*.bak*`、`*.vault.bak*` 与 `.venv/`。

## 功能概览

- **默认全屏 TUI 工作台**：交互式终端中默认进入三栏全屏 Textual 界面（左平台、中条目表、右详情），操作结果原地刷新，不再每步重印整屏菜单；窄终端自动降级为两栏/单栏布局。管道、重定向等非 TTY 环境自动使用原行式 REPL，也可随时用 `--cli` / `--tui` 强制指定。
- 按平台（如 `github`、`aws`）组织条目；每条目包含 `id`、`username`、`password`、`title`、`url`、`tags`、`notes` 以及自由键值表 `fields`（自定义字段以 `[键] [值] [删除]` 行直观编辑）。
- 主密码保护；所有落盘文件均为密文，权限强制 `0600`，采用原子写入。
- 内置 `secrets` 密码生成器：建库设主密码（行式）与 TUI 表单（`F2` 生成器弹窗，支持预览、重生成、回填）均可使用。
- **密码默认掩码、TUI 内绝不打印明文**：TUI 详情中密码与全部自定义字段值默认显示固定 8 位圆点 `••••••••`（不暴露长度）；`Space` 可临时揭示当前项（切行/切平台/开弹窗/失焦/锁屏立即恢复掩码），或一键复制到剪贴板并在 30 秒后条件自动清除。仅旧 `--cli` 模式保留“打印到终端”选项。
- 中英双语（English / 简体中文）：解锁前界面语言自动跟随系统 locale（可用 `--lang` 覆盖），解锁后按 `F7`（或点顶栏语言按钮）一键切换并持久化到密码库。
- **关键字子串搜索**（`/` 即时输入即时筛选）：跨平台名、账号、标题、网址、标签、备注与 `fields` 键值做不区分大小写子串匹配，**不搜索密码明文**；支持“全部平台 / 当前平台”范围切换（`Ctrl+F`）。
- 导入导出：JSON、通用 CSV，以及 Firefox / Chrome / Edge 浏览器导出的密码 CSV。TUI 导入向导为“后台解析暂存 → 无密码列的前 50 条预览 → 冲突策略（skip/overwrite/keep）→ 按钮或 `Ctrl+Y` 确认”；导出强制勾选“已了解明文风险”后才可执行，原子写入 `0600`。
- 数据安全与手动锁定：所有修改立即原子保存；检测到外部的进程改动库文件时弹出“重新加载磁盘 / 用我的版本覆盖 / 取消”三选处理，平时每 5 秒轻量检查只在状态栏亮琥珀色提示、绝不打断输入；`F9` 手动锁屏需重输主密码解锁，连续错 3 次退出。

## 安装与运行环境

- Python `3.10+`（开发与测试覆盖 Python `3.12` 和 `3.14`）。
- 用**系统 Python** 创建虚拟环境（不要使用临时沙箱 / IDE 内嵌运行时 Python，否则换到普通终端后 `.venv` 可能无法启动）：

```sh
cd /path/to/directory/Privacy-vault        # 你克隆仓库的路径
/usr/bin/python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

- 可选剪贴板工具（Linux X11 会话下使用“复制到剪贴板”功能时需要其一）：

```sh
# Debian / Ubuntu 二选一：
sudo apt install xclip
sudo apt install xsel
```

> Wayland 会话若未提供 `xclip`/`xsel` 兼容层，剪贴板功能会提示工具不可用；程序**不会**因此把密码打印到屏幕兜底。

### Windows 单文件 exe（可选）

仓库内置 PyInstaller 打包配置 `packaging/privacy-vault.spec` 与 GitHub Actions 工作流 `.github/workflows/windows-build.yml`：推送到 `main`、PR 或手动触发时，会在 `windows-latest`（Python `3.12`）上跑完整 `unittest`、构建单文件控制台程序 `PrivacyVault.exe`、执行 `--version` / `--help` / `--self-test` 冒烟、生成 `SHA256SUMS.txt` 并上传 artifact（`PrivacyVault-windows-x64`）。工作流默认只读权限（`contents: read`）；独立的 `release` job（仅该 job 有 `contents: write`）按以下规则自动发布：

- **合并到 `main` 且构建成功后自动 Release（版本号驱动）**：`release` job 读取 `privacy_vault/constants.py` 的 `APP_VERSION` 得到 `vX.Y.Z`；若该版本的 GitHub Release 尚不存在，则自动在当前构建提交上创建 tag 并发布 Release（附件 `PrivacyVault.exe` + `SHA256SUMS.txt`，自动生成 Release Notes）；若该版本已发布过则跳过，不会重复发版。
- **发新版步骤**：在改动中同步更新 `privacy_vault/constants.py` 的 `APP_VERSION` 与 `packaging/version_info.txt`（单元测试会强制两者一致，并校验 exe 版本资源），合并到 `main` 即可，无需手工打 tag。
- **手动推送 `v*` tag 仍受支持**：会校验 tag 名与 `APP_VERSION` 一致（例如 `APP_VERSION = "1.2.0"` 对应 `v1.2.0`），不一致则报错终止；PR 触发的运行只跑测试/构建，不发布 Release。

也可在 Windows 本机构建：

```powershell
python -m pip install -r requirements.txt -r requirements-build.txt
pyinstaller packaging/privacy-vault.spec --noconfirm
# 产物：dist\PrivacyVault.exe（默认库路径 %USERPROFILE%\.vault，可用 --vault 指定）
# 校验下载文件：CertUtil -hashfile PrivacyVault.exe SHA256（与 SHA256SUMS.txt 对比）
```

- 必须保留控制台子系统（spec 中 `console=True`），请使用 **Windows Terminal**（Win11 默认）或新版 conhost 运行；`--cli`、`--migrate`、全部 TUI 功能与快捷键（含 `F10` 打开配色选择列表）均与 Linux 版一致。
- exe 带自定义多尺寸图标（`packaging/privacy-vault.ico`）与 Windows 文件属性（产品名 `Privacy Vault`、版本号 `1.2.0` 等，见 `packaging/version_info.txt`）；可用 `PrivacyVault.exe --version` 与 `--self-test` 查看版本与离线自检（校验加密库与 TUI 模块已正确打包，不读写任何密码库）。
- Windows 剪贴板使用系统 Win32 API（纯 `ctypes`，无需安装 `xclip`/`xsel`）；30 秒延时条件清理在冻结 exe 中通过隐藏参数 `--clipboard-clean SECONDS` 复用自身进程实现（`CREATE_NO_WINDOW` 隐藏子进程，不闪黑框）。
- `ui.json` 在 Windows 下位于 `%APPDATA%\privacy-vault\ui.json`（若设置了 `XDG_CONFIG_HOME` 则优先使用）。
- 已知限制：单文件 exe 每次启动需解压到临时目录，冷启动比源码运行慢 1–3 秒；未签名 exe 可能触发 SmartScreen 提示，介意可自行签名或改用 onedir 打包。

### 运行方式与库文件路径优先级

```sh
# 默认打开 ~/.vault
.venv/bin/python vault.py

# 指定密码库（例如项目目录下的 ./.vault）
.venv/bin/python vault.py --vault ./.vault

# 模块方式运行
.venv/bin/python -m privacy_vault --vault ./.vault

# 强制旧行式交互菜单（重印菜单、yes 确认、打印/剪贴板双选项均保留）
.venv/bin/python vault.py --vault ./.vault --cli

# 强制全屏 TUI（要求 stdin 与 stdout 都是交互终端，否则报错退出码 2）
.venv/bin/python vault.py --vault ./.vault --tui

# 指定初始 TUI 键位方案（standard/vim）
.venv/bin/python vault.py --vault ./.vault --keymap vim

# 指定本次启动的 TUI 配色主题（Textual 内置主题名，如 dracula / nord / textual-light）
.venv/bin/python vault.py --vault ./.vault --theme dracula

# 环境变量指定库文件
VAULT_PATH=./.vault .venv/bin/python vault.py
```

库文件路径优先级从高到低：

| 优先级 | 来源 | 说明 |
| ------ | ---- | ---- |
| 1 | `--vault PATH` | 命令行显式指定，覆盖一切其他来源 |
| 2 | `VAULT_PATH` 环境变量 | 未传 `--vault` 时读取（自动展开 `~`） |
| 3 | `~/.vault` | 两者都未指定时的默认路径（`Path.home() / ".vault"`） |

**注意区分默认路径 `~/.vault` 与项目目录下的 `./.vault`**：它们是两个不同文件！如果你之前把密码库存放在项目的 `./.vault`，直接运行 `.venv/bin/python vault.py` 会去打开 `~/.vault`（若不存在还会提示新建空库）。

日常使用项目目录 `./.vault` 最省事的方式是设置 `VAULT_PATH`：

```sh
# 追加到 ~/.bashrc 后重新打开终端，或先执行 source ~/.bashrc
echo 'export VAULT_PATH=/home/user/Privacy-vault/.vault' >> ~/.bashrc
```

常用命令行参数（`--help` 中均可查看）：

- `--vault PATH`：指定库文件路径。
- `--migrate`：显式将 v1 旧格式库迁移到 v2 格式（详见下一节）。`--migrate` 优先于 `--cli`/`--tui`，始终在普通终端中交互完成，绝不进入 TUI。
- `--lang {zh,en}`：覆盖启动阶段语言（`zh` 中文，`en` 英文）。
- `--cli` / `--tui`：强制使用行式 REPL / 全屏 TUI，二者互斥（同时传入由 argparse 报错，退出码 `2`）。
- `--keymap {standard,vim}`：指定本次启动的 TUI 初始键位方案（不传则读取上次保存的偏好，默认 `standard`）。`--cli` 下该参数忽略。
- `--theme NAME`：指定本次启动的 TUI 配色主题（Textual 内置主题名，如 `dracula`、`nord`、`textual-light`；不传则读取上次保存的偏好，默认 `textual-dark`）。非法名称回退到已保存偏好/默认值；`--cli` 下该参数忽略。
- `--version`：打印程序版本号（如 `Privacy Vault 1.2.0`）并退出。
- `--self-test`：离线自检（校验 `cryptography` 加解密往返、`textual` 及 TUI 模块可导入、21 套主题清单可用；**不读写任何密码库**），逐项打印结果，末尾输出 `OK` 并返回 `0`，失败打印 `SELF-TEST FAILED: ...` 并返回 `1`。
- `-h` / `--help`：显示帮助（含示例与路径优先级说明）。早期未实现的 `--init` 参数已移除；当目标库文件不存在时会自动进入交互式建库引导，建库完成后**直接进入所选界面（默认 TUI）**。

### TUI / 行式 REPL 自动分流规则

| 场景 | 行为 |
| ---- | ---- |
| 默认（未传 `--cli`/`--tui`），`stdin` 与 `stdout` 都是 TTY，且已安装 Textual | 在普通终端完成解锁/建库（`getpass` 不回显）后，进入 Textual 全屏 TUI（备用屏幕缓冲区，退出后恢复原终端画面） |
| 默认模式，但 stdin 或 stdout 不是 TTY（管道、重定向） | 自动进入原行式 `run_repl` |
| 默认模式，TTY 环境但未安装 Textual（ImportError） | stderr 打一行提示后自动回退到行式 `run_repl` |
| `--cli` | 始终使用行式 REPL（即使 stdin/stdout 非 TTY 也沿用原 EOF 退出逻辑），无需安装 Textual |
| `--tui` | 强制 TUI：非 TTY 报提示并返回退出码 `2`；缺 Textual 在 stderr 输出安装指引并返回退出码 `1` |
| `--migrate` | 独立迁移流程，忽略 `--cli`/`--tui`，不进入 TUI |

## 重要：v1 → v2 格式迁移（破坏性变更）

### 为什么不能直接打开旧库

`v2` 改用 OpenSSL 标准 **AES-256-GCM**（`cryptography`）与 **Scrypt** 密钥派生；而旧版 `v1` 使用自实现的 PBKDF2 + 非标准纯 Python 分组/GCM 逻辑（其分组矩阵排布和 Tag 计算均不符合 FIPS-197 / NIST SP 800-38D 标准向量）。因此：

- **v2 文件不能被旧版程序打开**；v2 的密文也不能直接用标准 AES-GCM 去解 v1 文件。
- 项目保留了仅用于解密的 `legacy_v1` 只读模块（生产代码中没有任何 v1 加密函数；测试专用 v1 加密器放在 `tests/_legacy_fixture.py`）。

### 安全的手动迁移流程

**迁移前请务必先自行把 `.vault` 复制一份到独立/异地备份介质。**

1. 如果直接运行普通命令打开 v1 文件，程序会**立即拒绝**：
   - 不提示输入主密码、不进入菜单、不修改原文件；
   - 打印对应的迁移命令，并以退出码 `3` 退出。
2. 执行显式迁移命令（由你在自己的终端输入主密码）：

   ```sh
   .venv/bin/python vault.py --vault ./.vault --migrate
   ```

   流程与保障：
   - 输入主密码，最多 **3 次**机会（失败之间有 1.5～2.5 秒随机延迟）；全部失败退出码 `2`，原文件不动。
   - 内存中解密并解析 JSON 后，先打印预览：平台数、条目数、源/目标格式（v1 → v2）、KDF 参数说明。
   - 要求输入 `yes` 确认：**任何其他输入（包括空回车、Ctrl+D EOF、Ctrl+C）都会取消迁移**，退出码 `1`，原文件字节与修改时间不变，且不生成备份文件。
   - 确认后自动执行：
     1. 在同目录以排他创建方式写入 **0600 加密备份** `vault-v1-backup-YYYYMMDD-HHMMSS.vault`（若同名冲突自动追加 `-1`、`-2`，**永不覆盖已有备份、永不自动删除**；文件名以 `.vault` 结尾天然被 `.gitignore` 忽略），并回读校验备份字节与原始 v1 完全一致。
     2. 生成全新随机 16B salt 与新 Scrypt 密钥，用全新随机 12B nonce 加密为 v2 格式，通过原子写替换原路径文件。
     3. **从磁盘重新加载 v2 文件**，核对解密后的全部条目与语言设置与迁移前内存完全一致。
     4. 若原子写或重读校验任何一步失败：自动把备份的原始 v1 字节写回原路径（回滚），并保留 `.vault` 加密备份，向 stderr 打印错误并返回退出码 `4`。
   - 成功时返回退出码 `0`，打印备份文件的完整路径与正常解锁核对命令。
   - 对已经是 `v2` 的文件运行 `--migrate`：直接提示“已是 v2 格式，无需迁移”，返回 `0` 且不改动文件（幂等）。文件不存在返回 `1`；无法识别的文件格式返回 `2`。

## 主密码策略与解锁安全

- **硬下限 `2` 位**：长度 `< 2` 直接拒绝并要求重输；没有弱口令黑名单、不强制字符种类。
- **2～11 位强警告**：长度小于推荐值 `12` 位时打印明显警告（说明容易遭受离线字典爆破），但你确认后仍可使用。强烈建议使用 `12` 位以上随机密码，或直接用内置 `gen`（默认 20 位）生成。
- 首次设置手动主密码需输入两次确认；若通过 `gen` 生成并输入 `y` 采用候选密码，候选密码已在屏幕上展示一次，**不会要求你手工重输一遍随机串**（请采用前立即记录好）。
- 普通解锁最多尝试 **3 次**，每次失败后延迟 `1.5 + secrets.randbelow(1000)/1000` 秒（1.5～2.5 秒随机抖动），3 次失败以退出码 `2` 退出。
- 解锁前语言检测顺序：`--lang` 参数 > `LC_ALL` > `LC_MESSAGES` > `LANG`（以 `zh` 开头判为中文，其余或 `C`/`POSIX` 默认英文）。解锁成功后以库内保存的 `lang` 为准。

## 加密方案与 v2 文件格式

| 组件 | 选型 |
| ---- | ---- |
| AEAD 对称算法 | AES-256-GCM（`cryptography.hazmat.primitives.ciphers.aead.AESGCM`，OpenSSL 实现） |
| 密钥派生 | Scrypt（`cryptography.hazmat.primitives.kdf.scrypt.Scrypt`），输出 32B key |
| 默认 Scrypt 参数 | `N = 2^16 = 65536`（约 64 MiB 内存），`r = 8`，`p = 1` |
| Salt | 16 字节随机，建库及每次修改主密码时重新生成 |
| Nonce | 12 字节随机，**每次加密写入重新生成** |
| AAD | 固定字节串 `b"vault-v2"`（同时以 AAD 形式参与 Tag 认证） |
| Tag | 16 字节，拼接在密文末尾（`ciphertext || tag`） |
| 持久化写入 | 同目录临时文件 → `fchmod 0600` → 写入并 `fsync` → `os.replace` 原子替换 → 目录 `fsync`；库文件与导出文件权限均为 `0600` |

### 二进制布局（大端序，固定头部 51 字节）

```
偏移 (十进制)   字段             长度    固定/校验值
0  .. 3        magic            4B      "VLT1"
4             version          1B      0x02
5             kdf_id           1B      0x02 (Scrypt；0x01 预留给 PBKDF2-SHA256，v2 写入不使用)
6             n_log2           1B      log2(N)，默认 16；白名单 14..18
7  .. 8        r                2B      u16 BE，默认 8；白名单 1..32
9  .. 10       p                2B      u16 BE，默认 1；白名单 1..8
11            salt_len         1B      固定 16
12 .. 27       salt             16B     随机盐
28            nonce_len        1B      固定 12
29 .. 40       nonce            12B     随机 nonce
41 .. 42       aad_len          2B      u16 BE，固定 8
43 .. 50       aad              8B      b"vault-v2"
51 ..          ciphertext||tag  >=16B   密文 + 16B GCM Tag
```

**防篡改 / 防拒绝服务（DoS）白名单校验**：在跑 Scrypt 之前严格检查 magic、version、`kdf_id`、`n_log2`、`r`、`p`（并校验 `128 * n * r <= 512 MiB`）、`salt_len`、`nonce_len`、`aad_len`、`aad` 以及最小密文长度；任何越界或截断立即以参数错误终止（普通解锁提示解锁失败，不向外抛原始 traceback）。v1 只读迁移解析同样严格限制 `iters` 在 `100,000..5,000,000` 内（防止篡改头部触发数十亿次 PBKDF2 迭代），并校验 `salt_len=16`、`nonce_len=12`、`aad=b"vault-v1"`。

修改主密码（`--cli` 菜单 `9)` 或 TUI 按 `F4`）时先验证当前主密码，再生成新随机 salt 和新 key 重加密；如果保存失败会回滚内存中的 key/salt。

## 全屏 TUI 界面（默认交互模式）

### 解锁、建库与界面切换

- **解锁与首次建库留在普通终端**：进入 TUI 之前沿用原 `getpass` 主密码输入（不回显，3 次失败带 1.5～2.5 秒随机抖动后退出码 `2`）与建库确认；成功后 TUI 在终端**备用屏幕**运行，按 `Ctrl+Q`（或命令面板退出项）干净退出后自动还原原始终端画面。
- **语言与键位切换**：`F7` 切换中/英（立即持久化到密码库本身）；`F8`（或点顶栏键位徽章）在 `Standard` 与 `Vim` 键位方案间实时切换，并写入用户配置文件 `$XDG_CONFIG_HOME/privacy-vault/ui.json`（未设 `XDG_CONFIG_HOME` 时为 `~/.config/privacy-vault/ui.json`；Windows 下为 `%APPDATA%\privacy-vault\ui.json`）。该文件权限 `0600`（Windows 使用默认 ACL）、原子写入，**只存非秘密配置 `{"keymap": ..., "theme": ...}`**，键位与主题合并读写、互不覆盖，绝不写入任何密码或密钥；写入失败静默忽略，不影响使用。
- **配色主题（`F10` / `Ctrl+P`）**：内置 Textual 官方全部 21 套主题（默认 `textual-dark`，与旧版观感一致；另有 `textual-light`、`dracula`、`nord`、`gruvbox`、`catppuccin-*`、`solarized-*`、`tokyo-night`、`monokai`、`flexoki` 等，`ansi-dark`/`ansi-light` 依赖终端 16 色调色板）。`F10` 在主界面打开主题**选择列表**（不是循环切换），也可在 `Ctrl+P` 命令面板输入“配色/主题/theme”打开同一列表；`↑↓` 实时预览、`Enter` 应用并持久化到 `ui.json`、`Esc` 取消并还原原主题。切换只改变颜色变量，不改动任何布局与交互。
- **命令面板**：`Ctrl+P` 打开模糊/子串过滤命令面板（输入时字母只进搜索框、绝不触发列表快捷键），可执行新增/编辑/删除、导入/导出、修改主密码、切换语言/键位/配色主题、锁屏、退出等动作。

### 响应式布局

| 终端宽度 `w` | 布局形态 |
| ------------ | -------- |
| `w >= 100`（三栏） | 左平台列表（首项固定为“全部 (N)”）＋ 中条目表格 ＋ 右详情面板；选中“全部”时表格显示“平台”列，选中具体平台时隐藏平台列；`Enter` 打开选中条目编辑 |
| `72 <= w < 100`（中屏） | 隐藏右侧详情栏，改为按 `Enter` 弹出条目详情模态框查看 |
| `w < 72`（窄屏/单栏） | 隐藏左侧平台栏，表格带“平台”列；按 `p` 打开平台选择器切换平台 |

### 秘密显示、揭示与剪贴板规则（TUI 内无“打印到终端”）

1. **默认掩码**：详情面板中 `password` 以及全部 `fields` 自定义字段的值都显示为固定 **8 个圆点** `••••••••`（不暴露真实长度）；`username`、`title`、`url`、`tags`、`notes`、`id`（完整 id）、`updated_at` 正常显示。中间条目表格**不显示短 id 列，也不显示密码列**。
2. **临时揭示（`Space`）**：详情面板（或窄/中屏详情弹窗）聚焦字段按 `Space` 切换式揭示当前字段。**以下任一情况立即全部恢复掩码**：切换行/条目、切换平台、打开任何弹窗、按 `F9` 锁屏、应用失去焦点再返回（`AppBlur`/`AppFocus` 安全收回）。表单内的密码输入框默认也是掩码输入（`password=True`），可用 `F3` 或“显隐”按钮临时看明文、离开密码框（失焦）即恢复掩码；表单内自定义字段值默认明文显示以便直接编辑。
3. **剪贴板复制**：对条目按 `c`（Vim 亦可 `y`）复制密码；详情字段复制或 Vim `Y`/`C` 复制字段值。Linux 下沿用 `clipboard.copy_secret`（秘密通过 stdin 管道传给 `xclip`/`xsel`，不进命令行参数），Windows 下使用纯 `ctypes` 调 Win32 剪贴板 API（`CF_UNICODETEXT`，无需外部工具）；`clipboard.schedule_clipboard_clear` 启动独立子进程（Linux `python -m privacy_vault.clipboard --clean`，冻结 exe 使用隐藏参数 `--clipboard-clean`），30 秒后仅在剪贴板仍是该值时清除；状态栏显示倒计时，**即使退出 TUI 进程，30 秒条件清理子进程仍照常工作**。若缺少 `xclip`/`xsel`，状态栏只提示复制失败，**绝不把密码打印出来兜底**。

### Standard 与 Vim 双键位

`F8` 随时切换。下方快捷键栏（Footer）和按 `?` 打开的帮助面板都会随当前模式动态显示对应按键。

| 功能 | Standard | Vim（非输入状态） |
| ---- | -------- | ----------------- |
| 上下移动 | `↑` / `↓` | `k` / `j`（或 `↑`/`↓`） |
| 切换焦点栏（左平台 / 中表格 / 右详情） | `Tab` / `Shift+Tab` | `h` / `l`（或 `Tab`） |
| 跳首行 / 末行 | `Home` / `End` | `gg` / `G` |
| 新增条目 | `a` | `a` |
| 编辑选中条目 | `e` / `Enter` | `i` / `e` |
| 删除选中条目（弹确认框，默认焦点取消） | `d` / `Delete` | `dd` |
| 复制密码 / 复制字段值 | `c` 复制密码；`C` 复制当前详情字段值 | `y` 或 `c` 复制密码；`Y` / `C` 复制当前详情字段值 |
| 查看详情弹窗 / 平台选择器 | `v` 弹详情窗；`p` 平台选择器（任意宽度可用） | `v` 弹详情窗；`p` 平台选择器 |
| 搜索（即输即筛） | `/`（`Ctrl+F` 切换全部/当前平台范围） | `/`（`Ctrl+F` 切范围） |
| 平台管理（重命名/删除平台） | `m` | `m` |
| 导入 / 导出 | `F5` / `F6`（也可点顶栏按钮或 `Ctrl+P`） | `F5` / `F6` |
| 修改主密码 / 锁屏 | `F4` / `F9` | `F4` / `F9` |
| 帮助 / 语言 / 键位切换 / 配色 | `?` / `F7` / `F8` / `F10` | `?` / `F7` / `F8` / `F10` |

> **防误触铁律**：任何 `Input` 输入框聚焦时，所有字母键只用来打字、绝不触发快捷键（例如密码里含 `dd`、`gg` 直接正常输入；仅 `Ctrl+F` 在搜索框内用于切搜索范围）；所有删除（删条目、删平台）都会弹确认框且默认焦点在“取消”上。删除某平台最后一条条目时同时清理空平台，确认文案会明确说明。`Esc` 在列表/详情等非输入焦点下收回所有揭示并清空待处理的 Vim 组合键序列；在搜索框内按 `Esc` 清空搜索词并把焦点交回条目表。`Ctrl+C` 在 TUI 主界面等价于安全收回掩码（不会弹二次确认退出）；`q`（非输入状态）或 `Ctrl+Q` 干净退出（退出码 `0`）。

### 所见即所得条目表单（废弃“留空保留 / `-` 清空”）

- 新增/编辑弹窗直接预填当前值、就地修改，没有“留空保留”和 `-` 清空约定：**删空文本即把该字段保存为 `""`（tags 保存为 `[]`）**。
- `username` 去首尾空白后必须非空；密码**允许为空**且**绝不做 `.strip()`**（原样保存你输入的空格）。跨平台移动条目后，若源平台因此被清空则自动移除空源平台。
- 自定义字段 `fields` 以 `[键 Input] [值 Input] [删除]` 行列表编辑（“添加字段”按钮加行）：
  - 全空的行直接忽略；
  - 有值但键为空、键含 `=`、键超过 64 字符、或键重复（去空白后判重）→ 报错提示且不静默覆盖已有键；
  - 键合法时保留值的原始内容（含 `=`、空格、中文等）。
- `tags` 用英文逗号分隔（自动去空白去重）。
- **旧 `--cli` 规则完全不变**：行式界面仍然是“留空保留 / 输入 `-` 清空 / 输入 `yes` 确认”。

### 密码生成器（TUI `F2`）

在条目表单或修改主密码弹窗中按 `F2`（或点击“生成”按钮）打开生成器弹窗：

- 长度 `8～128`（默认 `20`）＋ 三种字符集模式（`1` 全字符集 / `2` 字母数字 / `3` 纯字母），实时显示候选密码预览。
- “重新生成”（按钮或 `F5`）换一组候选；“采用回填”把候选写回调用方密码框：从条目表单打开则回填条目密码框，从修改主密码弹窗打开则**同时回填新密码与确认密码两个框**。

### 自动保存与外部修改检测

- 所有编辑、删除、导入、改主密码、改语言均**立即原子写盘**（`0600`），状态栏显示最近一次保存时间（如 `已保存 14:32:05`），不需要手动按保存键。
- `VaultSession` 记录库的 `(st_mtime_ns, st_size)` 基线并用 `threading.RLock` 串行化写盘。
- **写前阻断 + 三选弹窗**：提交写操作前发现磁盘文件已被外部程序修改时，先在修改内存之前阻断并弹出三选对话框（默认焦点在“取消”）：
  1. **加载磁盘版本**：放弃本次操作，用内存中已有的主密码 key 解密磁盘新版本（无需重输主密码）；若磁盘文件损坏或无法解密，则明确提示并安全退出 TUI 返回非 `0` 退出码。
  2. **用我的版本覆盖磁盘**：以当前内存状态强制覆盖磁盘（`force=True`），刷新基线。
  3. **取消**：保留当前内存视图不变，不写盘（状态栏保留外部修改提示）。
- **每 5 秒轻量轮询只亮提示**：后台定时器仅做 `os.stat` 检查 `(st_mtime_ns, st_size)`，若外部有改动只在状态栏显示琥珀色 `[!]` 警告，**绝不自动弹窗打断你的输入**。

### 手动锁屏（`F9`）与 3 次失败退出

- 按 `F9`（或命令面板执行“锁屏”）立即收回所有临时揭示、清空搜索词，并盖上一块**完全不透明**的锁屏界面（`LockScreen`）。
- 锁屏界面下 `Esc`、`F9`、`q`、`Ctrl+C` 都无法绕过解锁（`Ctrl+Q` 仍可干净退出程序）。
- 解锁验证在后台线程执行 Scrypt 与密码核对（`service.verify_lock_password`），失败带 **1.5～2.5 秒随机延迟**；**连续输错 3 次**自动退出 TUI，退出后在 stderr 打印安全提示（不含密码）并返回**退出码 `2`**。
- 本工具**不做空闲自动锁定**（避免你长时间思考或抄密码时被打断）；离开座位请手动按 `F9`。

### TUI 导入向导（`F5`）与明文导出（`F6`）

- **导入向导（`F5`）**：
  1. 选格式（`json` / `csv` / `browser` 浏览器 CSV 自动识别）并输入路径（支持 `~`；**路径输入框内按 `Tab` 自动补全唯一匹配或公共前缀**，不触发焦点跳转）；
  2. 后台线程解析到暂存列表（`parse_import_file`），**绝不改动内存 `vault.data`**；
  3. 显示汇总（新增 / 重复 / 冲突 / 非法跳过条数）和**前 50 条只读预览表**——预览表只有“平台、账号、标题、网址”四列，**不显示密码列，也不显示自定义字段秘密值**；
  4. 选冲突策略单选（`skip` 跳过冲突[默认] / `overwrite` 覆盖密码 / `keep` 新旧都留），实时显示本次策略预计生效条数；当所选策略下没有任何可导入内容（例如全部是重复且策略为 skip）时，“确认导入”按钮自动禁用；
  5. 点击 **“确认导入”按钮**或按 **`Ctrl+Y`** 提交（无需打字 `yes`，也不用 `Ctrl+Enter`）。提交前在锁内复查外部修改并基于最新内存重新分类，随后复用 `commit_import`（深拷贝上应用 + 失败回滚 + 单次写盘），完成后状态栏提示新增与更新密码条数。若外部修改冲突则同样弹三选框处理。
- **明文导出（`F6`）**：
  - 选 `JSON` 或 `CSV`，路径默认是 `~/vault-export-YYYYMMDD-HHMMSS.json`（或 `.csv`）——**默认在用户家目录生成，绝不默认写进项目仓库目录**，也支持 `~` 与 `Tab` 补全。
  - **必须手动勾选“我已了解导出包含未加密明文密码”复选框**，否则“导出明文文件”按钮保持禁用，程序层面也不会执行导出。
  - 若目标同名文件已存在，先弹覆盖确认框（默认焦点“取消”）；**拒绝把导出写到当前正在使用的加密 `.vault` 库文件本身路径**（防止用明文覆盖毁掉加密库）。
  - 最终通过 `atomic_write` 以 **`0600`** 权限写入，成功后状态栏提示导出路径（不打印任何密码）。底层 CSV 的 `fields` JSON 编码、浏览器 CSV 识别与 `--cli` 完全一致（见下文导出格式说明）。

## 行式菜单（`--cli` / 非 TTY 回退）与交互操作说明

以下内容为旧行式界面（`run_repl`）的完整说明。在 `--cli`、非 TTY 自动回退、缺 Textual 回退场景中使用；TUI 模式不显示这些菜单。

解锁后进入主菜单（`11` 项 + `0` 退出，菜单编号与代码严格一致）：

```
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
请输出数字：
```

### 通用交互约定

- **退出与中断**：
  - 只有输入 `0`、`q`、`quit` 并回车（或在输入缓冲为空时直接按 `q`）才退出并自动保存。
  - **主菜单空回车不会退出**，只会重新打印菜单。
  - 终端原始模式下：缓冲为空按 `q` 立即退出；先输入了数字（如 `1`）再按 `q` **不会误退**（响铃提示忽略）。
  - 非交互终端（管道 / 重定向）遇到 EOF 会干净地保存退出。
  - `Ctrl+C` 第一次显示警告，第二次才保存退出（防止误触）。
- **打印、颜色与高亮规则**：
  - 普通 `println` 只把内容**原样打印一次**，绝不写入 `last_msg`；报错、警告、查询结果不会在下一条菜单上方被二次打印或误染成“成功状态”。
  - 只有显式 `set_status(...)` 的操作成功反馈（如“条目已添加”“导入完成”“已复制密码”）会在下一轮菜单上方以**金色**显示一次。
  - ANSI 颜色仅在 `sys.stdout.isatty()` 为真且未设置环境变量 `NO_COLOR` 时启用；重定向输出到文件或管道时是纯文本。开启颜色时 `paint_kv` 键名为青色、值为金色。
- **统一 1-based 序号与 `id` 前缀选择**：
  - 平台列表、条目列表、平台序号选择**全部从 `1` 开始**。
  - 在修改、删除、获取密钥时，条目选择框输入内容按以下优先级解析：
    1. **完整 `id` 精确匹配**；
    2. **`id` 前缀匹配**（长度 `>= 4` 位；列表里显示的 8 位短 id 可直接粘贴，唯一匹配即命中）；
    3. **1-based 纯数字序号**（落在 `1..条目数` 内；`0` 不是第 0 条，不会误选）；
    4. **账号子串匹配**（`username` 不区分大小写）。
    - 以上任意一步若匹配到**多条**结果，程序会列出候选条目的序号与 `id` 前缀供你缩小范围，**绝不擅自挑选第一条**；完全不匹配则明确提示未找到。

### 各菜单项细节

- **`3) 新增条目`**：
  1. 输入平台名（不存在则询问是否创建，平台名不能含 `/`、`\`、`..`、不能以 `.` 开头、最长 64 字符）与账号（不能为空）；
  2. 密码提示中可直接输入密码，或输入 **`gen`** 打开密码生成器；
  3. 可选字段子菜单（输入**回车或 `0`** 结束并保存）：

     ```
     1=标题  2=网址  3=API_KEY  4=标签（英文逗号分隔）  5=备注
     6=自定义字段(key=value)    7=删除自定义字段
     ```
     - 自定义字段格式为 `key=value`：按第一个 `=` 分隔，键名去空格后非空、不含 `=` 且不超过 64 字符；**值里可以包含 `=`**（如 `token=abc==`）。若把 `api_key` 值设为空则自动从 `fields` 移除。
     - `7` 删除自定义字段时会先列出当前字段的 1 起始序号，支持输入**字段名或序号**删除。

- **`4) 修改条目`**：选择平台与条目后进入子菜单（输入**回车或 `0`** 结束并保存）：

  ```
  1=账号  2=密码  3=标题  4=网址  5=API_KEY  6=标签  7=备注
  8=添加/修改自定义字段(key=value)  9=删除自定义字段
  ```

  **统一的留空 / 清空语义**：
  - **留空（直接回车）= 保留原值**（所有字段一致，包括 `tags`、`api_key`、`notes` 等，不再出现标题留空被清空而标签留空却保留的混乱）。
  - **输入单个 `-` = 清空该字段**：字符串清空为 `""`，标签清空为 `[]`，`api_key` 从 `fields` 中删除。唯一例外是**账号不能为空**，对账号输入 `-` 会提示并保留原值。
  - 密码项同样支持输入 **`gen`** 打开生成器。

- **密码生成器（`gen`）规则**：
  - 随机源为标准库 `secrets`（操作系统 CSPRNG），并用 `secrets.SystemRandom().shuffle` 打乱位置。
  - 长度：直接回车默认 **20** 位，可输入 **`8`～`128`** 的整数；超出范围提示重输。
  - 字符集三选一（直接回车默认 `1`）：
    - `1`：小写字母 + 大写字母 + 数字 + 标点符号（四类各至少出现 1 个）；
    - `2`：小写 + 大写 + 数字（各至少 1 个，无符号）；
    - `3`：纯字母（小写 + 大写，各至少 1 个，无数字无符号）。
  - 生成后展示一次候选密码并询问：`y`（或 `yes`）采用；`r` 用相同参数重新生成并展示；**其他任意输入返回手动输入密码提示**。
  - 生成器密码长度独立于主密码 2 位下限；若将长度设为 8～11 位用于主密码，采用时仍会打印一次主密码强度警告。

- **`6) 获取密钥`**：选定平台与条目后显示子选项（输入 `0` 或**空回车**直接返回，不展示任何秘密）：

  ```
  1) 打印到终端  2) 复制到剪贴板（30 秒后自动清除）  0) 返回
  ```

  - **选 `1`（打印到终端）**：打印账号、密码与自定义字段，随后**只打印一条诚实提示**：
    > 已打印到屏幕。可按 Ctrl+L 清屏；注意：终端滚屏历史仍可能保留记录，请自行处理。
    - 程序**不会自动清屏**、**不会触碰剪贴板**，也不再输出旧的英文二次提醒或“30 秒内手动清屏”的误导性承诺。该结果不触发金色状态高亮。
  - **选 `2`（复制到剪贴板）**：
    - 密码为空时提示未复制。
    - 复制工具优先使用 `xclip -selection clipboard`，未安装则回退 `xsel --clipboard --input`；密码通过 **`subprocess.run` 的 `stdin` 管道（`input=bytes`）** 传入，**绝不放进命令行参数列表、不经过 shell**，因此不会出现在 `ps` 进程列表里。
    - 复制成功后立即返回主菜单并提示：“已复制密码到剪贴板，30 秒后自动清除（若期间未被你覆盖）”。
    - 主进程同时通过 `subprocess.Popen` 启动一个独立后台清理子进程（`python -m privacy_vault.clipboard --clean 30`，新会话、无输出、通过子进程 stdin 管道把期望密串交给它，主进程不阻塞等待）。子进程先读完 stdin 再休眠 30 秒，然后读取当前剪贴板内容，**仅当当前内容与刚复制的密码逐字节完全一致时**才写入空字符串清除；若这 30 秒内你复制了其他东西，**不会**覆盖你的新剪贴板内容。
    - 若未安装 `xclip`/`xsel` 或复制命令失败：只打印复制失败提示，**绝不**把密码打印出来兜底。若复制成功但后台自动清除子进程启动失败：明确提示已复制但需**手动清空剪贴板**。

- **`7) 搜索`**：对关键字做**不区分大小写的子串搜索**（非正则、非拼写纠错），命中范围包含平台名、账号、标题、网址、备注、标签与 `fields` 的所有键和值。搜索词为空或没有命中时给出普通提示，均不触发金色高亮。

## 导入与导出（行式 `--cli` 的 `10) 导入/导出`）

> 本节描述 `--cli` 下的 `10) 导入/导出` 子菜单。TUI 下请使用 `F5` 导入向导与 `F6` 导出对话框（见上文），两者复用同一套底层解析、去重冲突和 `0600` 原子写入引擎，差别仅在交互确认方式：行式界面要求打字 `yes` 确认导入、`y`/`yes` 确认覆盖；TUI 用向导按钮或 `Ctrl+Y` 确认导入、勾选框+确认弹窗保护导出，且预览表绝不显示密码列。

菜单选项：
`a` 导出 JSON · `b` 导出 CSV · `c` 导入 JSON · `d` 导入 CSV · `f` 从浏览器 CSV 导入。

### 导出安全

- 默认文件名形如 `~/vault-export-YYYYMMDD-HHMMSS.json`（或 `.csv`），可直接回车采用或输入自定义路径。
- 若目标文件**已存在**：询问“是否覆盖？[y/N]”，只有输入 `y` / `yes` 才覆盖，否则取消导出。
- 覆盖确认后、写入前打印**明文导出警告**（导出文件包含未加密的密码明文！）。
- JSON 和 CSV 都通过 `atomic_write` 原子写入，权限严格为 **`0600`**（修复了旧版 CSV 用 `open("w")` 默认 `0644` 权限泄露风险）。导出成功通过 `set_status` 提示“已导出到 …”一次。
- CSV 格式与 `fields` 兼容：
  - 列顺序：`platform, username, password, title, url, tags, notes, fields`；`tags` 用 `;` 分隔。
  - `fields` 列导出为标准 **JSON 字符串**（如 `{"api_key": "abc", "note": "x=y"}`），能无损保留包含逗号、`=`、`;`、中文和引号的键值。
  - 导入 CSV 时先尝试 `json.loads`（且结果必须是 JSON 对象）解析 `fields`；解析失败则回退兼容旧版的 `k=v;k2=v2` 分号分隔格式。`tags` 同样优先兼容 JSON 数组字符串，否则按 `;` 分隔。

### 统一的安全导入流程（9.A）

适用于 JSON（`c`）、CSV（`d`）和浏览器 CSV（`f`）：

1. **纯暂存解析**：先把文件内容解析到内存 `staged` 列表，**绝不提前修改 `vault.data`**。非法平台名、非字典结构或不完整行会被跳过并单独计数（浏览器 CSV 要求 `url` 和 `username` 同时非空，且按 URL 主域推导出的平台名必须通过合法性校验）。
2. **自动 dry-run 预览**：自动分类并打印摘要，**不再询问“先试运行？[Y/n]”**：
   - 将新增 `X` 条；
   - 跳过完全重复 `Y` 条：`(platform 小写, username, url, password)` 四元组与库内已有条目完全相同，或与本次导入中更早出现的条目完全相同（同时防库内重复与文件内重复）；
   - 密码冲突 `Z` 条：同 `(platform 小写, username, url)` 但 `password` 不同；
   - 另有跳过 `W` 行非法/不完整数据（若有）。
   - 若没有新增也没有冲突，提示“没有可导入的新增内容”并直接结束，不提示确认。
3. **冲突策略**（仅当 `Z > 0` 时询问一次）：
   - `1` **跳过冲突项**（直接回车默认此项；输入无法识别的值也安全回落到跳过）；
   - `2` **用导入项覆盖旧密码**：保留原条目的 `id`、`created_at`、`tags`、`notes`、其他 `fields` 等全部字段，只更新 `password` 和 `updated_at`。若导入文件内同一 `(platform, username, url)` 出现多条不同密码的冲突行，按**最后一条密码**生效，完成摘要中的“更新密码条数”按实际更新的库内条目数计算。
   - `3` **新旧都保留**：把冲突项作为全新条目追加（分配**新的 UUID**，不与库内已有 `id` 冲突；旧条目原样保留）。
4. **严格 `yes` 确认提交**：只有输入恰好为 `yes` 才提交；其他任意输入、空回车、EOF 都会取消，**内存与磁盘零改动**。
5. **原子提交与回滚**：提交时在 `vault.data` 的深拷贝上应用变更并只调用一次 `save_vault`；写盘成功后才生效。若写盘抛出异常，自动把 `vault.data` 恢复为提交前的深拷贝快照，确保内存与磁盘保持一致，并向屏幕打印错误。

> 这彻底修复了旧版的严重 bug：旧版 JSON / 普通 CSV 在打印 dry-run 摘要之前就已经把条目 append 进了内存 `vault.data`，一旦用户随后正常退出，自动保存会把“试运行”的条目悄悄写进密码库。

### 从浏览器导入密码

支持 Firefox 和 Chrome / Edge 官方导出的 CSV（根据表头自动识别：两者都有 `url,username,password`，含 `name` 列判为 Chrome/Edge，否则为 Firefox）。

**浏览器导出步骤**：

- **Firefox**：地址栏输入 `about:logins` → 右上角 `⋯` → **导出登录信息…**
- **Chrome**：地址栏输入 `chrome://settings/passwords` → 右上角 `⋯` → **导出密码…**
- **Edge**：地址栏输入 `edge://settings/passwords` → 右上角 `⋯` → **导出密码…**

**导入注意**：

- 按 URL 主域自动推导平台名（例如 `https://www.github.com/login` → `github`，`https://gitlab.example.co.uk/` → `example`）。
- 导入条目的 `notes` 标记为 `imported from <browser>`；若已有同主域同账号条目，走上述冲突流程，不会盲目重复堆积。
- 程序**不会**直接读取浏览器加密的内部数据库（`logins.json` / `Login Data`），也不处理 DPAPI / NSS 密钥。
- 浏览器导出的 CSV 本身就是明文，导入完成后请妥善删除或安全擦除该 CSV 文件。

## 目录与模块结构

```
Privacy-vault/
  vault.py                        # 薄入口脚本（re-export 公共 API，兼容旧版 import vault）
  requirements.txt                # cryptography>=51.0.1, textual>=8.2.8,<9.0
  requirements-build.txt          # 构建依赖锁定（pyinstaller==6.22.3）
  README.md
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

所有测试均使用 `unittest`（无需额外测试依赖），**只在系统临时目录中生成合成测试库**，绝不读取或修改真实的 `./.vault` 或 `~/.vault`；所有剪贴板测试均 mock `subprocess`，**绝不触碰真实系统剪贴板**。TUI 测试使用 Textual 的 `App.run_test()` 无头驱动（`unittest.IsolatedAsyncioTestCase`），不弹出桌面窗口、不需要真实终端，并把键位配置文件路径隔离到临时目录。

推荐使用项目虚拟环境运行全部测试：

```sh
.venv/bin/python -m unittest discover -s tests -v
```

也可以使用保留的聚合入口一次跑完全部测试文件（兼容旧命令习惯）：

```sh
.venv/bin/python tests/test_vault.py
```

测试覆盖亮点：

- 用 OpenSSL ECB 验证 FIPS-197 AES-256 已知向量；用独立编写的 NIST SP 800-38D 参考 GCM 与 `AESGCM` 交叉对拍多组明文/AAD 长度，并固定标准 v2 测试向量。
- 从原始提交代码生成的固定 v1 金标准密文可被 `legacy_v1` 精确解密，而标准 `AESGCM` 无法解密 v1；`legacy_v1` 不含任何 `encrypt` 方法。
- v1/v2 头部防 DoS 边界、密文/Tag/nonce/salt 篡改拒绝、Scrypt 与标准库 `hashlib.scrypt` 结果一致性。
- 迁移的完整 CLI 流程：非 `yes` 取消零改动、密码错误 3 次退出、备份 0600 且被 `git check-ignore` 命中、模拟磁盘重读失败/写盘异常自动回滚为原始 v1 字节、普通启动遇到 v1 返回退出码 `3` 且不调用 `getpass`。
- 导入 dry-run 后即使立即保存，磁盘与内存也绝无暂存数据泄漏；三种冲突模式与写盘失败回滚；CSV/JSON 导出权限 `0600` 与覆盖确认。
- TUI 无头测试：三栏与窄/中屏布局切换、Standard/Vim 键位切换（含输入框聚焦时不误触快捷键）、固定 8 圆点掩码与临时揭示自动收回、剪贴板复制不泄露到屏幕、搜索不含密码明文、命令面板过滤不触发列表键、外部修改冲突三选处理、F9 锁屏不可绕过与 3 次失败退出码 `2`、改主密码后旧密码失效新密码可解密、导入预览表与截图 SVG 不含密码明文、导出强制勾选与禁止覆盖当前库自身。
- 上述两种测试入口均在 **Python 3.12**（项目 `.venv`）与 **Python 3.14** 下全量跑通；TUI 依赖 `textual>=8.2.8,<9.0`。
- 配色主题与 Windows 兼容：`tests/test_themes.py` 覆盖 21 套内置主题清单、`ui.json` 键位/主题合并持久化、`F10` 打开主题选择弹窗（取消还原、`Enter` 应用并持久化、弹窗打开时 F10 无效）、命令面板打开同一选择弹窗、`--theme` 透传；`tests/test_windows_support.py` 覆盖 Win32 剪贴板分发、冻结 exe 的 `--clipboard-clean` 子进程命令与无窗口标志、`%APPDATA%` 配置路径、无 `termios` 时的读菜单降级，以及 `--version` / `--self-test`（含失败路径）和打包资源一致性（ICO 多尺寸、版本资源与 `APP_VERSION` 同步、PyInstaller 版本锁定）。Windows 兼容性由 `.github/workflows/windows-build.yml` 在 `windows-latest` 上跑全量测试验证（其余 CLI 测试在 `tests/test_cli_commands.py`）。

## 开发说明：新增菜单项与界面分层

### 业务层与界面层分离

- `privacy_vault/service.py` 是**纯同步、非交互**业务层：函数签名接收/返回普通 Python 数据结构，内部**绝不调用 `input()`/`print()`**，也不导入 Textual；出错抛 `ServiceError(code, **params)`，由界面层调用 `.message(lang)` 转为本地化文案。行式 `commands.py` 与 TUI（`app.py` / `forms.py` / `io_wizard.py`）共用这一层。
- 界面层职责：行式界面负责 `input`/`yes`/`gen` 提示与打印；TUI 负责模态框交互、后台线程（Scrypt、导入文件解析等慢操作通过 `asyncio.to_thread` 放到工作线程，避免冻结 UI）、掩码与剪贴板。TUI 文案统一放在 `i18n.py` 的 `tui.*` 命名空间下，测试会扫描 `privacy_vault/tui/*.py` 里的 `tui.*` 字面量并强制校验中英两表键集合完全一致。

菜单项集中在 `privacy_vault/cli.py` 的 `COMMANDS` 列表中声明：

```python
COMMANDS: list[Command] = [
    Command("menu.list_platforms", cmd_list_platforms),
    Command("menu.show_platform", cmd_show_platform, pre_arg=lambda: None),
    # ...
    Command("menu.lang", cmd_language, fmt={"lang": lambda v: v.lang}),
]
```

- `label_key`：i18n 键，需同时存在于 `STRINGS["en"]` 和 `STRINGS["zh"]`（测试强制校验完整性及标签唯一性）。
- `handler`：签名为 `(io, vault)` 或 `(io, vault, pre_arg)`。
- `fmt`：模板占位符到 `vault -> value` 函数的映射（如切换语言项显示当前语言）。
- `pre_arg`：传给 handler 第三个参数的取值器（默认 `None` 表示在命令内部询问用户）。
- 退出编号固定为 `0`（`menu.quit`），由 `_print_menu` 和 `run_repl` 单独处理，不进 `COMMANDS`，因此菜单标签保持 `1)` 到 `11)`。

## 威胁模型与已知限制

### 能防御什么

在以下条件成立时，保护**静态落盘**的密码库不被他人直接读取：

- 库文件及备份文件权限保持 `0600`，存放介质未在锁屏/关机状态下被攻破；
- 你的**主密码足够强**（虽然程序为了兼容性允许 2 位硬下限，但短密码在暴力破解面前非常脆弱——程序对此有明确警告）；
- 解锁时刻操作系统、Python 解释器与终端未被恶意软件控制（无键盘记录器、无恶意进程读取进程内存）。

### 不能防御什么（请明确知悉）

1. **操作系统已被入侵 / 键盘记录 / 内存读取**：解锁后密钥与条目明文存在于本进程内存中；键盘记录器可直接记录主密码。**Python 语言层面的限制**：字符串（`str`）在解释器内不可变且可能被 intern 或复制，锁屏、掩码与切界面只能清除界面控件中的显示引用、收回临时揭示，**无法在物理内存上可靠清零（zeroize）所有历史字节**；只有操作系统与解释器不被攻破时才有意义。
2. **终端滚屏与终端录制**：**TUI 模式不会把任何密码打印到终端**，使用 Textual 备用屏幕，退出后原终端缓冲区不留密码（但预览/编辑表单内若手动临时揭示或明文编辑密码框，同机窥屏/录屏仍可见）。只有 `--cli` 模式选择“打印到终端”时，密码才会留在终端模拟器的回滚缓冲区（scrollback）里，甚至可能落入 `tmux`/`screen` 日志、终端录制或远程会话记录；`Ctrl+L` 只清理可视屏幕，**不一定清除滚屏历史**。
3. **X11 剪贴板共享窗口**：在 X11 下，剪贴板内容对其他运行中的 X11 客户端是**可读**的。选择复制到剪贴板后，虽然有 30 秒条件自动清除，但在这 30 秒内任何同机 X11 程序理论上都能读到该密码；且自动清除只在“剪贴板内容未被覆盖”时执行。请勿在粘贴到目标密码框之前复制其他内容。
4. **明文导出文件**：JSON / CSV 导出（无论是 TUI 强制勾选知情后导出还是 `--cli` 导出）与浏览器导出的 CSV 都是明文（虽然文件权限已加固为 `0600`）。用完请及时安全删除，切勿同步到公共云盘或提交到 Git。
5. **忘记主密码不可恢复**：本工具没有任何后门或找回机制。请像保管 SSH 私钥一样保管 `.vault` 密文备份，并把主密码记在可靠的离线位置。
6. **手动锁屏与自动锁定边界**：支持 `F9` 手动锁屏（需重输主密码解锁，连续错 3 次退出码 `2`），但**锁屏不会销毁内存中的解密密钥**，只遮挡界面与收回临时揭示；本工具**不提供空闲自动锁定**（长时间离开请按 `F9` 锁屏或 `Ctrl+Q` 退出），不提供云同步，不生成 TOTP 动态验证码，数据模型中也未预留相关专用字段。TUI 的 `ui.json` 只保存非秘密的键位名（`standard`/`vim`）与配色主题名（Textual 内置主题名），不含任何秘密信息。

## 备份建议

- 定期复制 `.vault` 密文到离线加密介质（如加密 U 盘）。由于 `.vault` 本身已是 AEAD 密文，复制密文文件不会暴露明文，但仍建议存放在可信介质上。
- 迁移到 v2 时程序自动生成的 `vault-v1-backup-*.vault` 是原始 v1 密文快照：它是旧格式备份，若未来不再需要回退到 v1，可在确认 v2 数据完好一段时间后自行妥善归档或删除（程序绝不会自动删除它）。
