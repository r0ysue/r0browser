# 在 Docker 中运行 R0Browser

镜像面向 `linux/amd64`，内置浏览器内核、CLI、Python SDK 和 Playwright。默认启动一个无头浏览器。启动内核需要联网和有效授权。

## 构建和发布

从源码构建时先执行下方的[构建命令](#从源码构建)。镜像使用本仓库的 Manager 运行时和 Python CLI，不需要总仓库。镜像默认运行无头浏览器，不提供 Manager 图形界面。

发布前运行 `python scripts/release.py version`。GitHub Actions 的 **Release Docker** 支持手动试构建。发布时选择与 SDK 一致的 `vX.Y.Z` 标签，勾选 `publish`，并在本仓库配置变量 `R0_RELEASE_ENABLED=true` 和密钥 `DOCKERHUB_USERNAME`、`DOCKERHUB_TOKEN`。验证通过后推送到 Docker Hub 和 `ghcr.io/r0ysue/r0browser`。

## 在本机验证

已在 WSL2 的 Ubuntu 中构建镜像时，可以直接在 PowerShell 运行下面的命令。按提示输入 API Key，输入时不会回显。

```powershell
wsl.exe -d Ubuntu -u root -- docker run --rm -it r0browser-local:0.3.6 r0btest https://www.r0browser.com/cli
```

`r0btest` 会打印内核版本、指纹来源、页面标题和验证结果，然后关闭浏览器。只检查镜像中的 CLI 版本无需授权。

```powershell
wsl.exe -d Ubuntu -u root -- docker run --rm --network=none r0browser-local:0.3.6 r0browser --version
```

## 启动浏览器服务

在有 Docker 权限的 Linux 终端中运行。WSL2 可从 PowerShell 用 `wsl.exe -d Ubuntu -u root` 进入。先通过本机的密钥管理工具设置环境变量 `R0_API_KEY`。

```bash
docker run --rm --name r0browser \
  -p 127.0.0.1:9222:9222 -e R0_API_KEY r0browser-local:0.3.6
```

看到 `r0browser is up` 后，在宿主机上用 Playwright 连接 `http://127.0.0.1:9222`。通过 CDP 可以完全控制浏览器，请只发布到回环地址。拥有 Docker 管理权限的用户可以查看容器环境变量。不要把密钥写进 Dockerfile 或提交到仓库。

- 只传 API Key 时使用本地 Linux 模板，默认时区为 `Asia/Shanghai`。可以用 `R0BROWSER_TIMEZONE` 和 `R0BROWSER_LANGUAGE` 指定时区和语言。
- Windows 和 macOS 云端采样需要已登录的账号。可设置 `R0_EMAIL`、`R0_PASSWORD` 和 `R0BROWSER_PLATFORM`。使用已有配置时，挂载只读 JSON 文件并将 `R0BROWSER_FINGERPRINT_CONFIG` 设为容器内路径。
- 容器服务和 `r0btest` 默认关闭 CDP 反检测，以便 Playwright 的 `page.set_content()` 正常完成。显式设置 `R0BROWSER_CDP_ANTI_DETECTION=1` 可以开启该选项。

在另一个终端执行 `docker stop -t 25 r0browser`。内核退出后，服务端的连接计数可能要等[租约到期](../docs/KERNEL-LEASE-2026-12-26.md)才减少。

## 从源码构建

在 `r0browser` 仓库根目录运行。构建时需要访问 Docker Hub、Debian、PyPI 和内核发布服务。

```bash
docker buildx build --platform linux/amd64 \
  -f docker/Dockerfile --load -t r0browser-local:0.3.6 -t r0browser-local:latest .
```
