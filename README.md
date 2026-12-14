# Basalt 启动器

[![version](https://img.shields.io/badge/version-0.3.0-blue)](https://github.com/Hjialiang/basalt-launcher/releases)
[简体中文](README.md) · [English](README.en.md)

给 [Basalt](https://github.com/jesdga95/basalt) 推理引擎做的本地图形启动器：管模型、配启动参数、看硬件与引擎指标、开局域网访问。**不含对话产品功能**——对话交给你的 Agent / 客户端，用这里给出的 `http://127.0.0.1:8080/v1` 接入。

界面用 Python 标准库起一个本地 HTTP 服务，再用 **WebView2 内置窗口**打开：不加载浏览器插件、不弹首次运行/导入向导、不产生独立的 Edge 配置目录。没装 WebView2 Runtime（机器极简）时自动回退到 Edge 应用窗口，再不行用默认浏览器。

> 窗口方式可在「设置 → 窗口」里切换：内置窗口 / Edge 应用窗口 / 默认浏览器标签 / 不自动打开。

## 下载安装（推荐）

最新版本 **v0.3.0**：[下载发行包](https://github.com/Hjialiang/basalt-launcher/releases/latest) · [更新日志](https://github.com/Hjialiang/basalt-launcher/releases)

1. 下载 `BasaltLauncher-v0.3.0-windows-x64.zip`
2. 解压到任意可写目录（不要放 `C:\Program Files`，除非用管理员运行）
3. 双击 `BasaltLauncher\BasaltLauncher.exe`

```
BasaltLauncher\
├─ BasaltLauncher.exe    内置 Python 运行时，不需要装 Python
├─ data\                 首次运行后写入设置/日志/WebView2 数据
└─ engines\              引擎版本装在这里（默认仓库）
```

- 内置窗口需要 **WebView2 Runtime**（Windows 11 自带，Windows 10 随 Edge 安装）；缺失时自动回退 Edge 应用窗口，再不行用默认浏览器
- 只有引擎 `basalt.exe serve` 需要 Python 3.10+ 和依赖，自检里可以一键修复
- 未签名，SmartScreen 提示「未知发布者」时选「仍要运行」

### 0.3.0 亮点

- **WebView2 内置窗口**：不再拉起整个 Edge，不加载插件、不弹首次运行/导入提示；窗口方式可切换
- **引擎管理**：默认 `engines\` 仓库、版本探测与切换、检查更新、镜像下载、zip 安装、删除旧版本
- **自检一键修复**：Python / CUDA 带进度条修复；uv 管理的 Python 自动建 `.venv`
- **设置自动保存**：改哪存哪
- **zip 发行包**：带 SHA256 与 GitHub 构建溯源

![概览](docs/overview.png)

## 功能

| 页面 | 内容 |
| --- | --- |
| **概览** | 引擎与模型两栏（版本、pid、端口、运行时长、体积、上下文、KV、加载状态、文件路径）；解码/预填充速度、草稿命中率；显存与内存；热门 `.basalt` 榜单；引擎日志 |
| **引擎管理** | 引擎仓库（默认在启动器目录 `engines\`，可改）、版本探测与一键切换、检查 GitHub 更新（含预发布）、国内镜像下载、自动解压安装并校验哈希、删除旧版本 |
| **模型管理** | 扫描模型目录里的 `.basalt`、手动导入、在运行页使用、打开位置、移除；只登记路径，不联网下载 |
| **运行** | 占用预估（显存/内存/硬盘三档 + 结论，跟着参数实时重算）；全部启动参数（端口、上下文、KV 精度与 KV 驻留、并发、视觉、专家表读取、投机窗口、专家缓存、显存/内存预留、附加参数、局域网）；启动/停止/重启；API Key；实时控制台；**一键填入实测推荐参数**。**模型运行中参数锁定，停止后可改** |
| **对话测试** | 自测用：每条回复附首字延迟、解码/预填充 tok/s、草稿命中率；统计条汇总本次会话；可调温度、最大输出、思考档位 |
| **监测** | CPU / 内存 / 磁盘 / 网络 / GPU 负载 / GPU 显存 六项实时指标，**每项都带折线图**；引擎侧指标；**专家图**——每格一个专家，蓝=显存、灰=内存、琥珀=SSD，亮的是最近 1 秒被用到的 |
| **设置** | 启动器自检（引擎目录、Python 自动探测、模型目录、显卡/CUDA/端口/自启/局域网/接口连通）、开机自启与自动运行、关闭行为、**窗口方式（内置 WebView2 / Edge / 浏览器）**、**外观（白天/夜间/跟随系统）**、**界面语言**、**登录**、榜单来源、局域网 Web 访问 |

## 多语言

界面支持 **简体中文 / 繁體中文 / English / 日本語**，在「设置 → 外观 → 界面语言」切换，立即生效并记住；默认跟随系统语言。

![English](docs/overview-en.png)

![日本語](docs/overview-ja.png)

侧栏底部还有一对快捷开关，不用进设置页就能切：

![侧栏快捷配置](docs/sidebar-quick.png)

实现方式：中文是源文案，其它语言是 `web/i18n/<locale>.json` 里的「中文原文 → 译文」字典。页面渲染出的文本节点、`placeholder`/`title`/`aria-label` 会被就地替换；轮询、弹窗、toast 之后的新文本由 `MutationObserver` 继续翻译。字典里还支持两类模板（`{name}` / `${x}` 占位符），用来覆盖后端拼出来的句子（如 `8080 由本启动器启动的引擎占用`）。

## 环境要求

- Windows 10/11（命名互斥体、HKCU 自启、netsh 防火墙、WebView2 Runtime；WebView2 随 Edge 自带）
- **运行发行版不需要 Python**：exe 内置 CPython 运行时
- **引擎需要 Python 3.10+**（建议 3.12），并装好引擎依赖：
  ```powershell
  python -m pip install numpy jinja2 pyyaml regex tqdm pillow pypdf psutil
  ```
  `basalt.exe serve` 是独立进程；「设置 → 启动器自检」会显示依赖是否齐全，也可以点「一键安装/修复」。
- Basalt 引擎（`basalt.exe`，从上游取；已验证 0.7.1 / 0.7.3）与一个 `.basalt` 模型包
- NVIDIA Blackwell 显卡（Basalt 引擎的要求，不是启动器的要求）

## 从源码运行（开发）

发行版用户直接用上面的 zip 即可，不需要这一节。

1. 把 Basalt 解压到任意目录，例如 `D:\AI\basalt-v0.7.3-windows-x64`；也可以在「设置 → 引擎目录」里直接指向它。
2. 模型 `.basalt` 放在任意目录，稍后在「模型管理」里导入即可。
3. 启动：

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1            # 带控制台
powershell -ExecutionPolicy Bypass -File .\run.ps1 -NoWindow  # 只起服务，自己用浏览器开
```

也可以 `python -m launcher.main`，或双击 `start.bat`。

脚本一览：

| 文件 | 用途 |
| --- | --- |
| `start.bat` | 双击启动（无控制台，用 pythonw） |
| `run.ps1` | 前台启动，带控制台，方便看报错；`-NoWindow` 只起服务 |
| `allow-firewall.ps1` | 管理员运行一次，放行 8799 端口的入站（局域网访问需要） |

5. 打开「设置 → 启动器自检」确认路径（服务端 Python 会自动探测），「运行」里挑模型、按显存调参数，点「保存并启动」。

首次启动会在 `data\` 下生成设置、日志和运行配置。**`data\` 里有访问码、API Key 与会话信息，已被 `.gitignore` 排除，不要提交。**

## 安全模型

两层，互相独立：

1. **访问码 = 地址里的路径前缀**。局域网地址形如 `http://<主机IP>:8799/<访问码>/`；不带这个前缀，远端一律 404（连重定向都没有）。它用来挡公网端口扫描脚本，**不是密码**。
2. **单用户登录**。打开 `/<访问码>/` 后要输用户名和密码；本机（`127.0.0.1`）免登录。

细节：

- 密码用 PBKDF2-HMAC-SHA256（20 万轮 + 随机盐）存散列，接口返回里不带散列
- 会话是 `HttpOnly` + `SameSite=Lax` 的 cookie，`Path` 就是访问码前缀，默认 24 小时，只存在内存里（重启失效）
- 连续失败达到阈值（默认 5 次）锁定该 IP 30 分钟，两者都能在设置里改；「解除所有锁定」一键清空
- 没设密码时，外部访问一律拒绝

![设置 · 登录](docs/settings-login.png)

## 界面

![运行](docs/run.png)

![监测](docs/monitor.png)

![模型管理](docs/models.png)

![设置 · 自检](docs/settings-check.png)

深色与窄屏：

![夜间](docs/overview-dark.png)

![窄屏](docs/responsive.png)

## 参数速查

| 参数 | 说明 |
| --- | --- |
| `--expert-cache` | 专家缓存：`auto` 或个数 |
| `--vram-reserve-mib` | 显存预留，Windows 上 ≥256 |
| `--ram-reserve-mib` | 内存预留 |
| `--kv` | KV 精度：`int8`（推荐）/ `fp16` / `nvfp4` / `q4_0` |
| `--max-running` | 并发槽位 |
| `--ple-io` | 专家表读取：`direct`（走 SSD）/ `ram`（锁进内存） |
| `--spec` | 投机窗口（MTP / DFlash2 草稿长度） |
| `--gpu-mode` | 多卡：`peer` / `split` / `tensor` / `pool` |

启动器把上面这些写进 `data\runs\<模型>.config.json`，再 `basalt.exe serve --config …`。

## 打包发布（zip 发行包）

发行版是一个 zip 包，里面是自包含的单文件 exe，外加两个空目录：

```powershell
python -m pip install pyinstaller pywebview
powershell -ExecutionPolicy Bypass -File tools\build.ps1 -Package
# 产物：dist\BasaltLauncher-v<版本>-windows-x64.zip（约 13.8 MB，含 WebView2 桥接）
```

压缩包结构：

```
BasaltLauncher\
├─ BasaltLauncher.exe   单文件，双击即可运行
├─ data\               空目录，运行时写入设置/日志/配置
└─ engines\            空目录，引擎版本装在这里
```

只构建 exe、不打包：`tools\build.ps1`。

要发布到本机的一个工作区目录（调试用）：

```powershell
powershell -ExecutionPolicy Bypass -File tools\deploy.ps1 -Exe
```

几点说明：

- **启动器自身零依赖**：exe 内置 CPython 运行时，用户机器不需要装 Python
- **引擎仍需 Python**：`basalt.exe serve` 是独立进程，需要带 `numpy / jinja2 / pyyaml / regex / tqdm / pillow / pypdf / psutil` 的 Python。这不是启动器能替它解决的，「设置 → 启动器自检 → **引擎依赖 · Python**」会直接列出缺哪些包和补装命令
- exe 未签名，首次运行 Windows SmartScreen 可能提示“未知发布者”，选“仍要运行”即可

## 发布校验（本程序未做代码签名）

发行版是**未签名**的自包含单文件 exe（在 zip 包里）。Windows SmartScreen 对没有下载声誉的新程序会提示「未知发布者」，选「仍要运行」即可；这不是签名缺失导致的错误，而是新包的正常表现。

想确认下载的文件完整、且确实来自本仓库的构建，可以这样校验：

**1. 对比 SHA256**

```powershell
Get-FileHash .\BasaltLauncher-v<版本>-windows-x64.zip -Algorithm SHA256
```

与 Release 附件里的 `SHA256SUMS.txt` 对照，两者必须一致。

**2. 验证构建来源（GitHub 构建溯源）**

```bash
gh attestation verify BasaltLauncher-v<版本>-windows-x64.zip --repo Hjialiang/basalt-launcher
```

**3. 自己从源码构建**（最彻底）

```powershell
python -m pip install pyinstaller pywebview
powershell -ExecutionPolicy Bypass -File tools\build.ps1
powershell -ExecutionPolicy Bypass -File tools\checksums.ps1
```

发布流程在 `.github/workflows/release.yml`：打 `v*` tag 后由 GitHub Actions 在干净的 Windows 运行器上构建、生成 `SHA256SUMS.txt`、写入构建溯源证明、上传到 Release。本地构建的产物不会进仓库（`dist/` 已忽略）。

> 维护者可以再给 `SHA256SUMS.txt` 做一次 GPG / minisign 签名（`tools/checksums.ps1` 会提示命令），公钥写进 README，用户据此验证「哈希本身」也没被替换。目前尚未做这一步。
>
> 想上架 winget：`packaging/winget/Hjialiang.BasaltLauncher.yaml` 是清单模板，填好版本、下载地址与 SHA256 后提交到 `microsoft/winget-pkgs`。

## 仓库与工作区

源码和运行环境分开放，互不干扰：

| 位置 | 角色 | 内容 |
| --- | --- | --- |
| `C:\AI-Models\git\basalt-launcher` | **代码仓库**（git） | 源码、文档、截图、开发工具；只在这里提交 |
| `C:\AI-Models\BasaltLauncher` | **工作区**（部署 + 运行） | `BasaltLauncher.exe` 或源码副本 + `data\`（设置/日志/运行配置/WebView2 数据；回退 Edge 时才有 `edge-profile`）+ 中英 README + 快捷方式；没有 `.git` |

改完代码后同步到工作区：

```powershell
powershell -ExecutionPolicy Bypass -File tools\deploy.ps1
# 或指定别的目标
powershell -ExecutionPolicy Bypass -File tools\deploy.ps1 -Target D:\Basalt\launcher
```

脚本只覆盖源码文件（`app.py`、`launcher/`、`web/`、脚本与文档），**不动 `data\` 和 `*.lnk`**；如果工作区还残留 `docs/`、`tools/` 之类的仓库专用内容，会顺手删掉。目标是 git 仓库时脚本会直接拒绝。

日常用法：在仓库里改 → 提交 → `deploy.ps1` → 重启工作区里的启动器验证。

## 项目结构

```
app.py                 入口（按路径执行也能找到包）
launcher/
  main.py              服务 + 单实例 + 心跳看门狗 + 窗口调度
  window.py            窗口层（WebView2 内置 / Edge / 默认浏览器回退）
  api.py               HTTP 路由、静态页面、登录闸门
  auth.py              密码散列、会话、失败锁定
  engine.py            引擎进程、配置生成、日志、状态
  engines.py           引擎仓库、版本扫描、下载/安装/切换
  fixers.py            一键修复 Python / CUDA
  models.py            .basalt 扫描与校验
  planner.py           占用预估（显存/内存/硬盘）
  telemetry.py         CPU/内存/磁盘/GPU/引擎指标
  probe.py             启动器自检
  settings.py          设置与路径
  hub.py               热门模型榜单（HuggingFace / ModelScope）
  net.py               局域网地址与防火墙
  pyenv.py             找可用的 Python
web/
  index.html app.js style.css   主界面
  login.html login.js           登录页
  i18n.js                       多语言运行时
  i18n/{en,ja,zh-TW}.json       词典
  logo.svg icon.ico …           图标
.github/workflows/
  release.yml          打 tag 自动构建 + 校验和 + 构建溯源 + 发 Release
packaging/winget/
  Hjialiang.BasaltLauncher.yaml   winget 清单模板
tools/
  build.ps1            打包单文件 exe（PyInstaller）
  package.ps1          打包 zip（exe + 空 data/engines）
  checksums.ps1        生成 SHA256SUMS.txt
  deploy.ps1           同步到工作区（-Exe 发布形态）
  regression.py        接口/权限/引擎回归测试
  extract_i18n.py      从源码抽文案，生成待翻译清单
  make_icon.py         重新生成图标
docs/                  截图
```

## 开发

**改文案 / 加语言**：中文直接写进 `index.html`、`app.js`、后端消息里；跑

```powershell
python tools/extract_i18n.py      # 生成 tools/i18n-source.json（新增的句子）
```

再补到 `web/i18n/*.json`（键就是中文原文）。想加一门语言：复制 `en.json`、翻译、在 `web/i18n.js` 的 `LOCALES` 与设置页下拉里加上即可。

**回归测试**：

```powershell
python tools/regression.py        # 需要启动器在跑、引擎可用
```

覆盖 49 项：接口可用性、设置保存、四种语言、引擎启停、对话统计、局域网 404/401/登录/退出、失败锁定与解除。

**图标**：`python tools/make_icon.py`。

## 数据与隐私

- 仓库不含任何模型、运行时、日志或密钥
- `data\`（设置、日志、运行配置、WebView2 数据）在本机生成，已被忽略
- 截图里的访问码与 API Key 是演示值，已在发布前作废
- 启动器只在 `127.0.0.1` 上起服务；只有你在设置里显式开启「局域网访问」才会监听 `0.0.0.0`

## 许可证

[Apache-2.0](LICENSE)。Basalt 引擎、模型与图标中的柱阵几何分别归各自作者所有。
