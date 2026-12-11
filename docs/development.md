# 开发

本文写给参与开发的人：从源码构建、运行测试与开发服务、生成的文件、文档和目录。现状、真机验收和工作规则见
[maintenance.md](maintenance.md)。下面的命令都在仓库根目录运行。

界面用 PySide6（Qt Quick）编写，以 Nuitka 打包；内核是内嵌 mihomo 的 Go 库，Windows 上运行在系统服务里，macOS
上运行在 NetworkExtension 系统扩展里，Linux 上运行在 systemd 服务里（[architecture.md](architecture.md)）。

## 从源码构建

需要 Python 3.14、[uv](https://docs.astral.sh/uv/) 和 Go 1.26 以上。安装包在对应的系统上构建：

构建工具 Nuitka 和 dmgbuild 在 `pyproject.toml` 的 `build` 依赖组里，版本固定并锁在 `uv.lock`，用 `uv run --group build`
带上它们。

- **macOS**：在 Apple Silicon 构建机上安装 Xcode、XcodeGen（`brew install xcodegen`）和 Rosetta 2。脚本分别用 arm64/x86_64 Python 编译，再合并；产物是双架构的 `build/app/OpenWeir.app`：

  ```bash
  uv run --group build python scripts/build_app.py --unsigned
  ```

  不带 `--unsigned` 时用钥匙串里的 Developer ID 证书和描述文件签名。不签名的 app 只能查看，不能激活系统扩展；签名
  但没有公证的 app 也不能激活。签名、公证和工程结构见 [apple/README.md](../apple/README.md)。
- **Windows**：另需 Visual Studio 的 C++ 生成工具（MSVC）和 NSIS 3.08 以上。产物是
  `build/windows/OpenWeir-<版本>-windows-x64-setup.exe`：

  ```bash
  uv run --group build python scripts/build_windows.py
  ```

  Windows 11 ARM64 上使用原生 ARM64 Python 构建，产物位于 `build/windows-arm64/`：

  ```powershell
  $env:UV_PYTHON_ARCH = 'aarch64'
  uv sync --frozen --python cpython-3.14.7-windows-aarch64
  uv run --frozen --group build python scripts/build_windows.py --arch arm64
  ```

  GUI 的 Python、PySide6 和原生扩展必须同架构；构建器会检查解释器及全部打包 PE 文件。Go 服务可交叉编译，GUI 使用
  对应架构的 Windows 构建环境。构建步骤见 [architecture.md](architecture.md) §10。
- **Linux**：只为本机架构构建，产物在 `build/linux-<x64|arm64>/`：`openweir/`（装成 `/opt/openweir`）、`symbols/` 和
  `OpenWeir-<版本>-linux-<架构>.deb`、`.rpm`（[package/linux/README.md](../package/linux/README.md)）：

  ```bash
  uv run --group build python scripts/build_linux.py                   # 目录树和两种安装包
  uv run --group build python scripts/build_linux.py --skip-packages   # 只到目录树
  uv run python scripts/build_linux.py --packages-only --format deb    # 用已有的目录树打包
  ```

  另需 C 编译器（`build-essential`）、`patchelf`（Nuitka 用）、binutils（`readelf`、`objcopy`），以及
  `package/linux/system-libraries.toml` 列出的运行库（Nuitka 和依赖检查要找得到它们；Debian 系上就是 CI 的
  `linux-package` job 装的那些），有 `dpkg-deb` 时还核对 `.deb`。nfpm 由脚本以 `go run` 取固定版本，不用另装。要发出去的
  包在 CI 里构建：x64 在 `ubuntu:22.04` 容器里（glibc 2.35），arm64 在 Ubuntu 24.04 上，换一台更新的机器构建会被
  glibc 版本的检查拦下。在开发机上不要装自己构建的包：维护脚本会以 root 启动服务（见下面"测试与开发服务"）。

  ARM64 上 Nuitka 查 DLL 依赖用的是 pefile（depends.exe 读不了 ARM64 程序，WinDepends 只能在 x64 上跑），x64 用的是
  depends.exe。Nuitka 4.2.2 对每个扩展模块和 DLL 递归查依赖，路上遇到的每个文件都用 pefile 完整解析一遍（数每个字节，
  解析导出表、资源、重定位等全部目录），关闭时还对整个进程做一次 `gc.collect()`，查过的结果也不跨调用保留；Qt6Core、
  Qt6Gui 这些大 DLL 几乎在每个模块底下，于是被解析上百次。一次发布构建里，Nuitka 的 Python 编译与优化阶段 x64 用
  4 分钟，ARM64 用 55 分钟。所以 ARM64 构建给 Nuitka 加上用户插件 `package/windows/nuitka_pefile.py`
  （`--user-plugin`），换掉 `getPEFileUsedDllNames()`：只解析导入表和延迟导入表，每个文件按路径、大小和修改时间只
  解析一次，不做 `gc.collect()`。结果必须与原函数完全一致：pefile 每个文件最多读 0x2000 个导入项（查找表和地址表
  都计数），原函数的完整解析先计了数，导入超过约 4096 个符号的文件第二遍读延迟导入表时会少读甚至读不到，所以插件
  也先按原顺序完整解析这两个目录，再做原函数的两次调用。`tests/test_nuitka_pefile.py` 在生成的 ARM64 样本上，以及 Windows 上本机 Python 和
  PySide6 的全部 PE 文件上，逐个对比两个函数的结果；CI 的 python 任务在 Windows runner 上跑它。

  不在 Nuitka 启动前用脚本打补丁，是因为 Nuitka 一开始会以 `-S` 重新启动自己，直接运行 `nuitka/__main__.py`，之前
  进程里的改动都不在了；用户插件在重启后的进程里、解析完参数才加载，早于任何依赖扫描。插件只认它照着写的 Nuitka
  版本（`NUITKA_VERSION`），版本不同或被替换的函数不在时直接让构建失败。升级 Nuitka 时要重新核对它，见
  [maintenance.md](maintenance.md) §5.4。

三个脚本都会先下载钉住版本的 GEO 数据（`scripts/fetch_geodata.py`）。发布用的安装包由 GitHub Actions 的发布工作流
构建（[release.md](release.md)）。

内核通过 go.mod replace 固定到 `openweir/mihomo` `Alpha` 分支上的内核发版提交（D38、D52），包含 Naive、AnyTLS+REALITY 和 Snell v4–v6。
用户配置与完整示例见 [mihomo 增强版配置指南](mihomo-fork.md)。
构建脚本启用 `with_naive`，并取 Go 模块图锁定的 Cronet 原生版本：Windows 携带 `libcronet.dll`，macOS 静态链接。
绑定与原生库必须一起升级；不要仅替换 DLL。普通无标签的 Go 测试/开发服务不含 Naive，可在 Mac 上这样验证：

```bash
go -C src/core test -race -tags with_gvisor,with_naive -run '^TestFork' ./internal/engine
go -C src/core run -tags with_gvisor,with_naive ./service -socket /tmp/openweir-dev.sock
```

Windows x64 / ARM64 原生配置测试使用 `with_gvisor,with_naive,with_purego`，测试进程的 PATH 需要包含同架构、锁定版本的 Cronet DLL
目录；已安装的服务只加载自身目录里的 DLL。Linux 同样用 `with_purego`，`LD_LIBRARY_PATH` 指向锁定版本的 `libcronet.so`：

```bash
native=$(go -C src/core mod download -json "github.com/sagernet/cronet-go/lib/linux_$(go env GOARCH)" | jq -r .Dir)
LD_LIBRARY_PATH="$native" go -C src/core test -tags with_gvisor,with_naive,with_purego -run '^(TestFork|TestNaiveRuntime)' ./internal/engine ./service
```

已安装的 Linux 服务只加载 `/opt/openweir/libcronet.so`。各目标的构建与验证均已接入 CI。
Go 1.27 的竞态运行时不支持 Windows ARM64，该平台运行普通测试与原生配置测试；竞态检查继续在其他受支持平台运行。

与 fork 联调时，可以用本地 `go.work` 将 `github.com/metacubex/mihomo` 替换为 fork 工作区；该文件不提交。
集成时先发布 fork，再更新 `src/core/go.mod` 的固定版本、go.sum 和许可证清单。使用 `GOWORK=off` 完成全部检查，
确保发布构建只依赖锁定的远端代码。共享 resolver 使用 `Load` / `Store`，hosts 树构建完成后发布，不修改已发布的树。

## 测试与开发服务

```bash
uv sync
```

运行测试：

```bash
uv run pytest
```

```bash
go -C src/core test ./...
```

端到端测试让界面连真实的开发服务，经混合端口访问本机起的 HTTP 服务。默认跳过，这样运行（测试自己构建服务；
`OPENWEIR_E2E_SERVICE` 可指向已构建的服务，`OPENWEIR_E2E_SCREENSHOTS` 可指向保存截图的目录）：

```bash
OPENWEIR_E2E=1 uv run pytest tests/e2e
```

CI 还运行 `uv run ruff check .`、`uv run ruff format --check .`、`uv run pyright` 和 `go test -race ./...`。

CI 按改动范围选择任务，规则集中在 `scripts/ci_changes.py`。main 推送与最近成功的祖先 CI 提交比较，PR 与 merge-base
比较；未知路径、缺少历史或无法查询成功基线时跑全量。纯说明文档只运行变更判断和 `CI result`，`DESIGN.md`、配置示例
及随包资源仍按构建输入检查。Python 改动保留 macOS arm64/x64、Windows x64/ARM64、Linux x64/arm64 测试、E2E，以及 macOS、Windows 和 Linux 打包；Go 改动保留对应的内核与宿主验证，`_linux.go` 只选 Linux 上跑的 `go`、`e2e`、`tun` 和 Linux 打包。`package/linux/`、`scripts/build_linux.py` 和 hicolor 图标选 `python` 和 Linux 的两个 job。推送 develop 时只要构建一个平台的安装包就构建全部，预览版才齐全。
需要完整复测时，在 Actions 中手动运行 CI 或重新运行全部 jobs；配置必需检查时使用始终返回结果的 `CI result`。

**开发服务**：服务的二进制在 macOS 和 Linux 上可以作为前台进程运行（`-socket`），以普通用户身份监听一个本地 socket，
不创建 TUN，不改系统代理、路由和 DNS（[architecture.md](architecture.md) §11）。Linux 上它就是发布版那个
`openweir-service`，只是不用 `-system`；以 root 运行时拒绝启动。从源码运行的界面不找 `/run/openweir/control.sock`，
只连 `OPENWEIR_DEV_SOCKET` 指的开发服务，所以开发机上装没装 OpenWeir 都不影响。`scripts/dev.py` 一步构建并启动它，
再打开界面；配置和设置放在临时目录（`--data` 可指定目录，保留到下次），不读写用户数据目录，退出界面时停止服务。
支持 `--lang en|zh`、`--appearance light|dark`：

```bash
uv run python scripts/dev.py
```

也可以分开启动：先运行开发服务，再让界面经 `OPENWEIR_DEV_SOCKET` 连它（这时配置和设置在用户数据目录里）：

```bash
go -C src/core run ./service -socket /tmp/openweir-dev.sock
```

开发服务默认不取 subconv 的路由模板（D54，[routing.md](routing.md) §8.9），只有节点的订阅因此和端到端测试里一样用
"我的方案"；要像发布版一样取模板，加 `-routing-template`。

```bash
OPENWEIR_DEV_SOCKET=/tmp/openweir-dev.sock uv run openweir
```

**预览**：用模拟宿主和示例数据预览界面，不需要服务。可以用 `--lang en|zh`、`--appearance light|dark` 指定语言和外观；
`--development` 模拟开发服务拒绝 TUN 和系统代理，`--crowd 2000` 模拟大量连接：

```bash
uv run python scripts/preview.py
```

需要 TUN 的测试只在 CI 的网络命名空间或测试机里做，不在开发机上建 TUN。

**Linux 上的准备**：界面的测试离屏运行（`QT_QPA_PLATFORM=offscreen`），PySide6 要几个系统库：Debian、Ubuntu 上是
`libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3 libglib2.0-0t64 libx11-6`（Ubuntu 22.04、Debian 12 上是
`libglib2.0-0`），`test_fonts` 还要彩色 emoji 字体 `fonts-noto-color-emoji`。测试不碰系统的凭据库（`tests/conftest.py`
在整个会话里拒绝它，免得 GNOME Keyring 弹出解锁窗口挂住测试）。Linux 专有的 Python 依赖（secretstorage、jeepney、
cryptography）只在 Linux 上安装；在 macOS、Windows 上运行 pyright 时它们的导入要么在 `sys.platform` 判断之后，要么带
`# pyright: ignore[reportMissingImports]`，CI 在三个平台上都跑 pyright。

**网络命名空间里的 TUN 测试**（只在一次性的 Linux 虚拟机或容器里，要 root；CI 的 `tun` job 就是这样跑的，命令见
`.github/workflows/ci.yml`）：先编出测试，再建 `md-tun`、`md-srv` 两个命名空间并用 veth 连起来，在 `md-srv` 里起
HTTP（IPv4 和 IPv6）和 UDP 回显服务，然后在 `md-tun` 里运行：

```bash
go -C src/core test -c -tags tuntest -o /tmp/engine-tun.test ./internal/engine
sudo env OPENWEIR_TUN_TEST=1 OPENWEIR_TUN_TARGET=http://10.201.0.1:8080/ \
  OPENWEIR_TUN_TARGET6='http://[fd00:200::1]:8080/' OPENWEIR_TUN_OUTBOUND=md-veth0 \
  ip netns exec md-tun /tmp/engine-tun.test -test.run '^(TestPinnedTUN|TestCrashedTUN)$' -test.v
```

测试拒绝在宿主机的网络命名空间里运行；`TestOwnedTUN`、`TestFDTUN` 另要 `OPENWEIR_TUN_UDP_TARGET`，`OPENWEIR_TUN_STACKS`
选栈（[architecture.md](architecture.md) §11）。

## 生成的文件

修改 `proto/` 后重新生成 Go 与 Python 的协议绑定，修改 [DESIGN.md](../DESIGN.md) 的 token 后重新生成 `Theme.qml`，
改动界面文案后更新翻译目录（源文是中文，英文在 `src/openweir/translations/en.ts`）。用以下命令重新生成；本地可加 `--check`
检查是否一致。CI 的主题与翻译一致性由 pytest 检查，协议绑定在相关输入变化时单独检查：

```bash
uv run python scripts/gen_protocol.py
```

```bash
uv run python scripts/gen_theme.py
```

产品标识（显示名、bundle id、服务名、URL scheme 等）只写在根目录的 `product.json`（D49）。修改后重新生成 Go 的
`src/core/internal/product/product_gen.go`，测试会检查两者一致：

```bash
uv run python scripts/gen_product.py
```

```bash
uv run python scripts/gen_i18n.py
```

README 和使用指南里的截图（`docs/images/`）由下面的脚本生成：在 offscreen 平台渲染真实界面，宿主和数据与预览相同，
窗口 1280 × 800、2 倍像素，浅色和深色各一张。账号页（`accounts`）在单独的窗口里登录回环端口上的假服务商，与
`preview.py --provider` 相同，其余截图里没有账户。标题栏、侧栏上沿、字体和设置页随运行的平台变化，所以在 macOS 上
生成。界面改动涉及截图里的页面时重新生成，逐张看过后与改动一起提交；只更新其中几张时把名称写在后面，如
`overview proxies`：

```bash
uv run python scripts/gen_screenshots.py
```

协议、视觉、文案、表结构的改法和依赖升级，见 [maintenance.md](maintenance.md) 第 5 节。

## 文档

用户文档：[使用指南](usage.md)、[mihomo 配置指南](mihomo-fork.md)、[隐私说明](../PRIVACY.md)。

开发与维护资料：

| 文档 | 内容 |
| --- | --- |
| [维护与发布](maintenance.md) | 验收要求、发布步骤、数据迁移与工作约束 |
| [设计决策](decisions.md) | 各模块共用的设计约定 |
| [系统架构](architecture.md) | 进程、权限、配置准入、控制协议与宿主实现 |
| [界面设计](ui.md) | ViewModel、宿主接口、页面行为与设置 |
| [存储设计](storage.md) | 数据库、备份格式和云端提供方 |
| [分流设计](routing.md) | 规则模型、配置拼装与方案格式 |
| [链式出口设计](exits.md) | WARP、VPN Gate 与 Tor 预留设计 |
| [组网设计](mesh.md) | Tailscale、ZeroTier、EasyTier 的接入与生命周期 |
| [服务商账户设计](accounts.md) | 登录服务商、订阅变成配置、账号页与只读的账单 |
| [发布与更新](release.md) | 安装包、更新校验、诊断和许可证生成 |
| [macOS 原生开发](../apple/README.md) | 管理库、系统扩展、签名、公证与 iCloud |
| [视觉规范](../DESIGN.md) | 视觉 token、交互和文案规则 |

## 内核参数参考

维护配置示例时，按 `src/core/go.mod` 锁定的版本核对参数、互斥条件和服务端要求：

- [mihomo 增强版 Naive 说明](https://github.com/openweir/mihomo/blob/51372aa1272caef1e8ba30160f67221caf64d1d2/docs/naive.md)
- [Naive 参数与校验](https://github.com/openweir/mihomo/blob/51372aa1272caef1e8ba30160f67221caf64d1d2/adapter/outbound/naive_options.go)
- [AnyTLS 参数与模式互斥](https://github.com/openweir/mihomo/blob/51372aa1272caef1e8ba30160f67221caf64d1d2/adapter/outbound/anytls.go)
- [REALITY 参数](https://github.com/openweir/mihomo/blob/51372aa1272caef1e8ba30160f67221caf64d1d2/adapter/outbound/reality.go)与[握手实现](https://github.com/openweir/mihomo/blob/51372aa1272caef1e8ba30160f67221caf64d1d2/component/tls/reality.go)
- [Snell 参数](https://github.com/openweir/mihomo/blob/51372aa1272caef1e8ba30160f67221caf64d1d2/adapter/outbound/snell.go)与[v6 传输](https://github.com/openweir/mihomo/blob/51372aa1272caef1e8ba30160f67221caf64d1d2/transport/snell/v6.go)
- [Nowhere NW3 说明](https://github.com/openweir/mihomo/blob/51372aa1272caef1e8ba30160f67221caf64d1d2/docs/nowhere.md)
- [OpenWeir 的内核集成与约束](architecture.md)

## 目录

| 路径 | 内容 |
| --- | --- |
| `proto/` | 控制协议 schema 与 protoc 版本锁 |
| `src/core/` | Go 模块：`internal/` 是 engine、控制分发器、帧编解码等；`service/` 是 Windows 服务入口；`apple/` 编成 macOS 扩展用的 C archive |
| `src/openweir/` | Python 界面：宿主客户端、models、viewmodels、QML |
| `apple/` | macOS 管理库与系统扩展（XcodeGen 工程） |
| `package/` | Nuitka 入口、图标、许可证文本、磁盘映像的背景、Windows 安装器 |
| `scripts/` | 代码生成（协议、主题、翻译、图标、许可证）、构建与打包、开发工具 |
| `tests/` | Python 测试；`tests/e2e` 是端到端测试 |
| `testdata/` | Go 与 Python 共用的协议样本 |
