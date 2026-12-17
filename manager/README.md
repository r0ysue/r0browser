# R0Browser 管理器

桌面版 0.2.0。界面使用 React 和 Vite，Python 在本机提供管理 API、MCP 和静态页面。开发时直接使用本目录中的 Python 源码，不依赖已安装的 R0Browser SDK，也无需本地运行官网或 Java 工程。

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

- 启动脚本默认将开发数据放在仓库的 `.runtime/manager/`，将浏览器内核放在 `.runtime/kernels/`，保留用户明确设置的 `CLEARCOTE_MANAGER_DATA` 和 `R0_BROWSER_KERNELS_DIR`。相同数据目录一次只运行一个管理服务。
- 本地服务只监听回环地址。完整登录、在线授权和下载内核依赖可用的 R0Browser 服务。未安装内核时仍可验证本地页面与状态接口。SDK 和管理器的版本号分开维护。
- 启动脚本使用进程环境传递配置，避免将凭据写入命令行或仓库。共享日志前移除个人数据。运行账号相关的集成测试应使用独立测试环境。
- 页面代码在 `src/`，本地服务入口为 `server.py`，平台适配在 `platform_compat.py`。界面改动后运行 `npm run build --prefix manager` 并刷新页面。Python 变更后重启服务。

## 测试和许可

完整测试所需的额外依赖由根目录的全量构建安装。参见[构建与验收](../docs/development.md)、[管理器 MIT 许可](LICENSE)与[第三方说明](THIRD_PARTY_NOTICES.md)。
