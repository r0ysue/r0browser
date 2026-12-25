# AI & 自动化快速开始

第一次使用，先让 Agent 做一次只读检查。你会看到授权状态、浏览器内核状态和可用操作数量。整个过程不需要把邮箱、密码或 API Key 发给 Agent。

## 1. 安装 CLI

在 **运行 Agent 的电脑** 上打开 [官网下载页](https://www.r0browser.com/download#cli-install)，选择 Windows 安装版或 Linux 便携版。Windows 安装时勾选添加到 PATH。打开新终端，运行 `r0browser --version`，确认显示 0.3.2 或更高版本。

## 2. 配置 R0_API_KEY

打开管理器的 **AI & 自动化**。顶部的卡片会显示 API Key 状态和套餐有效期。请确认套餐有效，按使用方式任选一项。

### Windows 桌面应用

1. 在 Windows 开始菜单搜索“编辑帐户的环境变量”。
2. 在“用户变量”中点“新建”，变量名填 `R0_API_KEY`。点击页面顶部的“复制 API Key”，粘贴到变量值并保存。
3. 完全退出 Agent 和终端，重新打开 PowerShell，运行 `r0browser auth status --json`。

这会为当前 Windows 用户保存密钥。共用电脑更适合下面的临时方式。

### PowerShell 临时使用

先运行下面的命令，等提示出现后再复制上方 Key，粘贴并回车。输入时密钥不会明文显示。

```powershell
$env:R0_API_KEY = [Net.NetworkCredential]::new("", (Read-Host "R0_API_KEY" -AsSecureString)).Password; r0browser auth status --json
```

### Linux Bash 临时使用

先运行下面的命令，再在提示处粘贴 Key 并回车。输入时屏幕不会显示字符。

```bash
read -rsp "R0_API_KEY " R0_API_KEY && export R0_API_KEY && echo && r0browser auth status --json
```

**成功标志** 是输出中的 `"source": "api_key"` 和 `"state": "ready"`。使用临时方式时，从刚才的终端启动 Agent。新开的独立终端不会继承这个设置。

## 3. 发给 Agent 的第一条指令

只复制下方文字到支持执行终端命令的 Agent。

> 请运行 r0browser agent --json，只告诉我授权和内核是否就绪，以及支持多少项浏览器操作。不要输出密钥。

如果 Agent 报告授权就绪并列出操作数量，连接已成功。这个检查不会创建环境，也不会启动浏览器。

### 试着打开浏览器

第一次启动前，在同一终端执行 `r0browser init --json` 准备浏览器内核。如果还没有浏览器环境，请先在管理器的“浏览器环境”里新建一个专用测试环境，这会占用一个环境名额。然后把下方指令发给 Agent。

> 用 r0browser agent --json 检查授权和内核。就绪后，先让我选择一个已有环境，再打开空白页，读取页面快照并告诉我当前网址。不要创建环境或输出密钥。

预期返回 `about:blank`。在同一台电脑、相同服务模式和数据目录下，“AI & 自动化”中的“浏览器任务”会显示已连接的任务。你可以暂停、继续、手动接管或允许移交。结束任务会断开 Agent，保留浏览器窗口。

## 遇到问题

| 看到的情况 | 怎么处理 |
| --- | --- |
| 找不到 r0browser | 回到 Agent 运行的电脑，检查 CLI 安装路径是否在 PATH 中，重新打开终端和 Agent。 |
| `missing` 或 `AUTH_REQUIRED` | 在 Agent 实际使用的终端重新做第 2 步。 |
| `API_KEY_INVALID` 或 `KEY_OR_PLAN_INACTIVE` | 查看“AI & 自动化”顶部的 Key 状态和到期时间，确认使用的是当前账号的有效 Key。 |
| `runtime.kernel` 为 `missing` | 执行 `r0browser init --json`，等内核准备完成后再试。 |
| 管理器能识别 CLI，Agent 却找不到 | “AI & 自动化”只检测管理器进程。让 Agent 自己运行 `r0browser --version` 和 `r0browser auth status --json`，只报告状态。 |

需要导出 `SKILL.md` 或检查管理器的授权来源时，展开“本机检测与进阶用法”。更多命令见 [CLI 使用说明](cli.zh-CN.md#ai-automation)。
