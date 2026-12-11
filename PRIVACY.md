# 隐私说明

OpenWeir 是网络代理客户端。OpenWeir 本身没有账户，不收集使用数据，不做统计、广告或崩溃上报，开发者没有接收任何数据的
服务器。登录 OpenWeir 服务商是可选的；登录后，账户的请求只发给那个服务商，见下面的"服务商账户"。
下面列出会离开本机的数据，以及本机保存的数据。

## 会离开本机的数据

| 场景 | 发往 | 内容 |
| --- | --- | --- |
| 下载和更新订阅 | 订阅链接所在的服务器 | 一次普通的 HTTP 请求：订阅链接（常含令牌）、你的 IP、User-Agent `OpenWeir/<版本> (Windows、macOS 或 Linux) clash.meta`。由界面以当前用户身份发出，跟随系统代理设置；订阅默认每 12 小时自动更新一次，可以按订阅关闭 |
| 连接代理 | 配置里的节点和服务器 | 内核按配置连接节点；配置里的 proxy provider 和规则集由内核按配置下载；策略组的延迟测试访问配置里的测速地址 |
| 路由模板 | subconv 的 CDN 主机（`cdn.jsdmirror.com`、`fastly.jsdelivr.net`、`testingcf.jsdelivr.net`、`gcore.jsdelivr.net`、`cdn.jsdelivr.net`）和 GitHub（`raw.githubusercontent.com`） | 导入或更新订阅时，内核最多每 6 小时下载一次公开的路由模板和它的清单：你的 IP、Go 默认的 User-Agent，不带订阅内容。订阅没有可用的规则、按模板分流时，模板里的规则集由内核按配置从同一主机下载 |
| 地区旗帜 | jsDelivr 与它的镜像（`cdn.jsdmirror.com`、`fastly.jsdelivr.net`、`testingcf.jsdelivr.net`、`gcore.jsdelivr.net`、`cdn.jsdelivr.net`），都不通时是 GitHub（`raw.githubusercontent.com`） | 首页第一次需要显示某个地区的旗帜时，下载这个地区的圆形旗帜（circle-flags 2.9.0 的一个 SVG 文件）：你的 IP、是哪个地区的旗帜、User-Agent `OpenWeir/<版本> (Windows、macOS 或 Linux) clash.meta`，不带订阅内容。由界面以当前用户身份发出，跟随系统代理设置；每个地区在每台机器上只下载一次，之后读本机的副本；窗口隐藏时不下载 |
| GEO 数据更新 | 配置指定的下载站点，默认是 GitHub（MetaCubeX/meta-rules-dat） | 启用自动更新时，按配置周期更新正在使用的数据库，默认周期为 24 小时。请求从界面进程发出，遵循系统代理设置；完全退出界面后暂停，下次打开补查 |
| 检查更新 | GitHub（`api.github.com`） | 一次不带认证的请求：你的 IP、User-Agent `openweir/<版本>`。自动检查默认开启，可以在设置页"关于"里关闭；下载安装包和 `SHA256SUMS` 也来自 GitHub |
| 注册 WARP 出口 | Cloudflare（`api.cloudflareclient.com`） | 只在你注册时：内核新生成的公钥、随机的设备标识、时间、语言 `en-US`。请求经你选择的"经由"节点发出，Cloudflare 看到的是节点的 IP。之后经 WARP 出口的流量由 Cloudflare 转发，适用 Cloudflare 的隐私政策 |
| 使用 VPN Gate 出口 | VPN Gate（`www.vpngate.net`）和它的志愿者服务器 | 打开出口后，内核经你选择的"经由"节点下载公开的服务器列表，VPN Gate 看到的是节点的 IP。之后经这个出口的流量由志愿者运营的服务器转发 |
| 组网 | 组网服务的控制服务器和网络里的其他设备 | 配置里有 Tailscale、ZeroTier、EasyTier 出站，或在应用里添加了网络时，内核按配置连接它们的服务；Tailscale 的登录页在你的浏览器里打开 |
| iCloud 备份（仅 macOS） | Apple（CloudKit） | 只在你开启时：备份快照（见下面的"备份"）存进你自己 iCloud 账户的私有数据库 |
| Google Drive 备份 | Google（`accounts.google.com`、`oauth2.googleapis.com`、`www.googleapis.com`） | 只在你登录后：登录时浏览器打开 Google 的授权页；之后界面以当前用户身份、跟随系统代理设置，换取访问令牌，读取账户的邮箱，把备份快照存进你自己 Google 云端硬盘里本应用专属的隐藏目录。退出登录时向 Google 撤销授权 |
| 服务商列表 | GitHub（`raw.githubusercontent.com`），不通时依次是 jsDelivr 与它的镜像（`cdn.jsdmirror.com`、`cdn.jsdmirror.cn`、`fastly.jsdelivr.net`、`gcore.jsdelivr.net`、`cdn.jsdelivr.net`）；列表里服务商的站点 | 打开登录服务商的第一步时，下载公开的服务商列表（openweir/assets 仓库的 `providers.json`）：你的 IP、User-Agent `OpenWeir/<版本> (Windows、macOS 或 Linux)`。列表里有标志的服务商，每次运行从它自己的站点下载一次标志：你的 IP 和同样的 User-Agent，不带账户或订阅内容。由界面以当前用户身份发出，跟随系统代理设置 |
| 服务商账户 | 你登录的 OpenWeir 服务商（你输入的地址） | 只在你登录后：登录、同步订阅和下载配置，拨动「自动续费」时发送这个开关，退出登录时结束会话。详见下面的"服务商账户" |

GitHub、jsDelivr 与它的镜像、Cloudflare、VPN Gate、组网服务、Apple、Google、服务商列表里的服务商和你登录的服务商收到数据后如何处理，适用它们各自的隐私政策。点击网页上的"一键导入"链接只会在 OpenWeir 里预填订阅
链接和名称，由你确认后才下载。

## 服务商账户

服务商是部署了 OpenWeir 面板、提供订阅的第三方，不是 OpenWeir 的开发者。只在你登录后，OpenWeir 才向你输入地址的那个
服务商发出下面的请求（登录前只有服务商列表里的标志，见上表）；请求由界面以当前用户身份发出，跟随系统代理设置。

- **登录**：先读取服务商公开的站点信息、登录方式和人机验证设置，确认这是 OpenWeir 服务商；再发送你输入的邮箱或用户名
  和密码，或邮箱验证码，开启了两步验证时还有它的验证码。服务商可能按 IP 和 User-Agent 给新的登录发提醒邮件。
- **每个请求**都带你的 IP、User-Agent `OpenWeir/<版本> (<系统>)`（下载配置时另加 `clash.meta`）和按界面语言的
  `Accept-Language`（`zh-CN` 或 `en-US`）；登录后的请求还带登录令牌。令牌只发给这个服务商的地址，不跟随重定向。
- **同步与配置**：读取账户的订阅列表和每份订阅的账单（套餐、状态、用量、到期），下载订阅的配置；服务商只提供订阅链接时
  下载它给的链接（可能在另一个主机上），不带令牌。运行中至少每 30 分钟同步一次，另外在启动后、显示「订阅」页或「账号」页时、从服务商的网页
  回到 OpenWeir 后和切换界面语言后同步；配置按各自的自动更新间隔更新。
- **「账号」页**：只显示同步来的订阅，不读取钱包、在售的套餐和订单；拨动「自动续费」时发送这个开关。OpenWeir 里不能
  购买：续费、购买、充值、查看订单、付款、修改密码和两步验证都在浏览器里打开服务商的网页，OpenWeir 不经手付款信息。
- **退出登录**：请求服务商结束这次登录，再删除本机的令牌；没有网络时只删除本机的令牌。

本机保存服务商的地址、站点名、账户名（常是邮箱）、服务商那边的用户 id 和每份订阅的账单信息，登录令牌在系统凭据库；
订阅链接只在内存里（见下面的"本机保存的数据"）。

## 本机保存的数据

- **订阅、覆写、分流方案和设置**：在用户数据目录的 `openweir.db` 里，Windows 是 `%LOCALAPPDATA%\OpenWeir\`，macOS 是
  `~/Library/Application Support/OpenWeir/`，Linux 是 `~/.local/share/OpenWeir/`（设了 `XDG_DATA_HOME` 时在它下面）。
- **运行中的配置**：Windows 上服务把当前用户的配置存在 `C:\ProgramData\OpenWeir\`，只有系统和你本人能读，用于开机后
  恢复连接；Linux 上存在 `/var/lib/openweir/users/<你的 uid>/`，只有 root 和你本人能读；macOS 上存在系统扩展自己的目录里。
- **服务商账户**：登录过的服务商的地址、站点名、账户名、服务商那边的用户 id，以及服务商每份订阅上次同步的账单信息
  （套餐名、状态、用量和到期，不含订阅链接）也在 `openweir.db` 里。
- **WARP 账户、组网密钥、Google 和服务商的登录**：在应用里注册的 WARP 账户、添加组网时填的密钥、登录 Google Drive
  得到的令牌和登录服务商得到的令牌存在系统凭据库（Windows 凭据管理器、macOS 钥匙串、Linux 的 Secret Service，如 GNOME
  钥匙环、KWallet），不进数据库、备份或诊断信息。组网的登录状态和设备身份由内核存在运行中的配置所在的目录里。
- **地区旗帜**：下载过的旗帜在用户数据目录的 `flags/circle-flags-2.9.0/`，只是公开的图片，删掉后需要时重新下载。
- **服务商列表**：服务商的标志存在用户数据目录的 `providers/logos/`，上次取到列表的来源记在 `providers/source`；列表本身
  不存。都是公开内容，删掉后需要时重新下载。
- **日志**：内核日志只在内存里，由你在日志页导出；Windows 服务自己的运行日志（启动、停止、出错）在
  `C:\ProgramData\OpenWeir\service.log`，Linux 服务的在系统日志（journal）里，`journalctl -u openweir` 可以查看。
- **崩溃记录**：界面的未处理异常和致命堆栈保存在用户数据目录的 `crashes/`；Go 宿主的 panic 和运行时致命错误
  保存在其 home 下的 `crashes/`。它们可能含文件路径、错误内容、源代码行或堆栈中的敏感数据，不主动读取局部变量。
  专用日志在启动及界面维护时清理，保留最多 30 天、20 份、64 MiB；崩溃写入期间可能暂时超过限额。
- **原生报告**：Windows 安装器只为 `OpenWeir.exe` 和 `openweir-service.exe` 配置本地小型转储，每进程最多 5 份，
  不配置完整内存转储。界面转储位于 `crashes/native/`，服务转储位于系统保护的服务目录；启动时按 30 天、64 MiB 清理。
  macOS 使用操作系统的崩溃报告，应用只查找当前用户报告目录内标识属于 OpenWeir 的报告，不清理系统报告。
  小型转储仍可能含少量内存中的数据。操作系统自己的诊断共享由系统设置控制，OpenWeir 不上传这些报告。

Windows 卸载时可以选择删除订阅、设置和日志；凭据库里的账户、密钥和令牌留着，可以在凭据管理器里删除。
Linux 上 `apt purge` 删除服务在 `/var/lib/openweir` 里保存的配置，`apt remove`、`dnf remove` 保留它；你自己的数据目录和
凭据库里的内容都不删，需要时自己删除 `~/.local/share/OpenWeir/`。

## 备份

设置页可以把订阅、覆写、分流方案和同步的设置导出成一个文件。**备份不加密**，里面有订阅链接（常含令牌）和本地配置
的原文，原文里可能有组网出站的凭据；不含凭据库里的 WARP 账户和组网密钥。登录过的服务商的地址、站点名、账户名（常是
邮箱）和服务商那边的用户 id 也在备份里，服务商的登录令牌和订阅链接不在，恢复后要重新登录。请像保管密码一样保管它。

云端备份也不加密，内容与导出的文件相同，能登录对应 Apple 账户或 Google 账户的人都能看到；开发者看不到：

- **iCloud**（仅 macOS）：快照存在你自己 iCloud 账户的私有数据库里，占用你的 iCloud 空间。
- **Google Drive**：快照存在你自己 Google 云端硬盘里本应用专属的隐藏目录（appDataFolder），占用你的云端硬盘空间，
  在云端硬盘里看不到；OpenWeir 只申请这个目录的权限，读不到你的其他文件。退出登录后快照仍在，可以在设置页"删除云端
  备份"。

## 诊断信息

设置页"关于"里的"诊断信息"只在你导出时生成一个 zip 文件，保存在你选择的位置，OpenWeir 不会上传它。分享给别人之前，
请自己检查内容：

| 文件 | 内容 |
| --- | --- |
| `about.json` | OpenWeir、Python、Qt 的版本，操作系统与架构，界面语言，导出时间；Linux 上另有发行版的 ID 和版本号（os-release 的 `ID`、`VERSION_ID`，如 `ubuntu`、`24.04`）、桌面名（如 `GNOME`、`KDE`，不认识的写 `other`）、会话类型（`wayland` 或 `x11`）和安装包格式（`deb` 或 `rpm`） |
| `host.json` | 服务或系统扩展报告的版本与运行状态 |
| `settings.json` | 设置，以及订阅、覆写和分流的概况：订阅只有序号、类型、节点数、更新时间这类信息，不含名称、链接、路径和原文；覆写和规则只有有无和条数，不含内容；登录过的服务商只有个数和是否已登录，服务商的订阅只有接入方式和状态，不含地址、站点名、账户、用户 id 和令牌 |
| `mihomo.log` | 日志页里内核日志中的警告和错误（日志页最多保留 5000 条），不含逐条记录访问的普通日志；网址一律写成 `https://<redacted>` 这样，不含订阅链接和其中的 token。**仍含连接失败的网站和节点名** |
| `crashes.json` | 可读取的崩溃报告的类型、时间、大小及来源可用性，不含文件路径、错误内容或原始报告 |

诊断信息只向凭据库确认每个服务商是否还保存着登录，不写出令牌，也不读其他凭据；不含数据库文件。

「崩溃报告」中的「导出…」是独立操作，会说明原始内容的范围，再保存到你选择的 zip。
一次最多导出 20 份、64 MiB，单份最多 32 MiB；不为了读取报告而连接 VPN、提升权限或改变目录权限。
Windows 仅收集你本人目录内可读取的服务日志；macOS 系统扩展容器和系统级原生报告需要管理员单独提取。
「清除…」只删除界面自己的异常日志，系统和服务报告保持原有归属。崩溃记录不进入本地或云端备份。
