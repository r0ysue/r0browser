# R0Browser 管理器

桌面版 0.2.2。界面使用 React 和 Vite，Python 在本机提供管理 API、「AI & 自动化」功能和静态页面。开发时直接使用本目录中的 Python 源码，不依赖已安装的 R0Browser SDK，也无需本地运行官网或 Java 工程。

## 启动管理器

在仓库根目录使用 CPython 3.11、Node.js 22.20 或更高版本和 npm。Windows 可以在 PowerShell 中运行以下命令。

```powershell
.\setup-manager.ps1
.\start-manager.ps1
```

准备脚本创建 `.venv311`、安装依赖并构建 `manager/dist/`。Windows 默认请求独立管理窗口。只需要本地 HTTP 界面时，使用 `.\start-manager.ps1 -NoOpen -Port 19740` 并打开 [本地管理器](http://127.0.0.1:19740/)。如果端口已占用，另选端口。服务在前台运行，关闭窗口不一定会停止服务，请在终端中按 Ctrl+C 停止。

macOS 或 Linux 使用以下命令。macOS 需要 Swift 编译器和 Cocoa、WebKit 框架。Linux 如已安装 C 编译器、pkg-config、GTK 3 和 WebKit2GTK 4.1 开发包，准备脚本会编译原生窗口宿主。也可直接在浏览器中打开本地管理界面。

```bash
PYTHON=python3.11 bash setup-manager.sh
bash start-manager.sh --no-open
```

去掉 `--no-open` 可请求桌面窗口。用环境变量 `R0_MANAGER_PORT` 设置 Shell 脚本监听的端口。当前仓库支持源码运行，不包含平台安装器、生产签名工具或已编译的浏览器内核。

## 数据和外部服务

- 新装默认走国际站（https://api.r0browser.dev）。只有电脑使用中国大陆时区、系统显示语言为简体中文时，登录页和主界面才显示线路选择。仅更改应用语言、IP 或设置 UTC+8 不会打开入口。
- 两站的账号、套餐、授权缓存、环境和代理分开保存。国际站数据在数据目录下的 `international/` 中。国内站沿用原目录，旧国际站的登录文件不会被新站使用。切换前请关闭正在运行的环境。切回原线路后可以继续使用该线路已有的数据。
- 用 `r0browser account mode` 查看当前线路。符合条件时可用 `r0browser account mode set cn` 保存国内站选择，用 `r0browser account mode set global` 切回国际站。国内站的线路参数、保存值和 JSON 输出统一使用 `cn`。旧版已保存的国内站选择和账号仍可读取。
- 国内站登录和启动授权会并发检查 `api.r0browser.com` 和 `api-global.r0browser.com`，优先使用先就绪的入口。两个入口都属于国内站，共享账号和数据目录。检测不携带账号凭据。国际站仅使用 `api.r0browser.dev`。支付和软件更新保持原有地址。
- `--region cn`、`--region global` 或环境变量 `R0_REGION=cn`、`R0_REGION=global` 可临时覆盖已保存的选择。其他电脑忽略已保存的国内站选择，明确指定国内站会报错。
- 启动浏览器时不传授权地址。配套内核自行检查系统时区、显示语言和用户偏好。临时选择优先，其次读取数据根目录下的 `cloud-mode.json`，其中 `cn` 表示国内站、`global` 表示国际站。请搭配支持双站选址和验签的内核使用。
- 上线模式下可在登录页点击「网络检测」，无需登录。检测按管理器的网络设置依次检查域名解析、TCP、代理隧道、TLS 证书、HTTP 响应和云端就绪状态，并对照服务端时间。使用代理时由代理解析目标域名，检测不发送代理凭据，可能收到 407。检测只访问公开的 `/api/v1/public/ready`，不验证账号或登录权限。
- 点击「复制报告」可分享文本。最近一次报告保存在数据目录的 `logs/network-check.txt`，不会自动上传。报告包含各步骤的结果和耗时、证书通用名、颁发者、时间、序列号及指纹。若 24 小时内最近一次登录失败，还会单独显示失败时间、请求路径和错误码，以便和本次检测对照。
- 启动脚本默认将开发数据放在仓库的 `.runtime/manager/`，将浏览器内核放在 `.runtime/kernels/`，保留用户明确设置的 `CLEARCOTE_MANAGER_DATA` 和 `R0_BROWSER_KERNELS_DIR`。相同数据目录一次只运行一个管理服务。
- 本地服务只监听回环地址。完整登录、在线授权和下载内核依赖可用的 R0Browser 服务。未安装内核时仍可验证本地页面与状态接口。SDK 和管理器的版本号分开维护。
- 启动脚本使用进程环境传递配置，避免将凭据写入命令行或仓库。共享日志前移除个人数据。运行账号相关的集成测试应使用独立测试环境。
- 页面代码在 `src/`，本地服务入口为 `server.py`，平台适配在 `platform_compat.py`。界面改动后运行 `npm run build --prefix manager` 并刷新页面。Python 变更后重启服务。

## 测试和许可

完整测试所需的额外依赖由根目录的全量构建安装。参见[构建与验收](../docs/development.md)、[管理器 MIT 许可](LICENSE)与[第三方说明](THIRD_PARTY_NOTICES.md)。
