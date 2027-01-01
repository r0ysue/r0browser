export type Platform = "setup" | "windows" | "linux";

export const authCommands = {
  Desktop: "r0browser auth status --json",
  PowerShell:
    '$env:R0_API_KEY = [Net.NetworkCredential]::new("", (Read-Host "R0_API_KEY" -AsSecureString)).Password; r0browser auth status --json',
  Bash: 'read -rsp "R0_API_KEY " R0_API_KEY && export R0_API_KEY && echo && r0browser auth status --json',
};

export type Topic = { title: string; body: string; examples: string[] };
export type Chapter = { id: string; title: string; items: Topic[] };

export const dockerRepository = "r0ysue/r0browser";
const image = dockerRepository + ":latest";

export function dockerCommands(international: boolean) {
  const run = (command = "") =>
    international
      ? `-e R0_REGION=global ${image}${command ? " " + command : ""}`
      : `-e R0_REGION=cn -e LANGUAGE=zh_CN ${image} sh -c "ln -snf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime && exec r0browser-entrypoint${command ? " " + command : ""}"`;
  return {
    build: `docker buildx build --platform linux/amd64 -f docker/Dockerfile --load -t ${image} https://github.com/r0ysue/r0browser.git#main`,
    test: `docker run --rm -it ${run("r0btest https://example.com")}`,
    service: `docker run --rm --name r0browser -p 127.0.0.1:9222:9222 -e R0_API_KEY ${run()}`,
  };
}

export function chapters(
  english: boolean,
  platform: Platform,
  agentPrompt: string,
  international: boolean,
): Chapter[] {
  const docker = dockerCommands(international);
  const linux = platform === "linux";
  const portable = platform === "windows";
  const tr = (zh: string, en: string) => (english ? en : zh);
  const topic = (title: string, body: string, ...examples: string[]): Topic => ({
    title,
    body,
    examples: examples.map((example) =>
      portable ? example.replace(/\br0browser(?= )/g, ".\\r0browser.exe") : example,
    ),
  });
  const chapter = (id: string, title: string, ...items: Topic[]) => ({ id, title, items });

  return [
    chapter(
      "install",
      tr("安装与自检", "Install and verify"),
      topic(
        tr("选择安装方式", "Choose a package"),
        linux
          ? tr(
              "Linux x64 需要 glibc 2.28 或更高版本。校验 SHA-256 后按下载页说明解压并添加到 PATH。没有图形桌面时使用 --headless。",
              "Linux x64 requires glibc 2.28 or later. Verify SHA-256, extract the archive and add the CLI to PATH as shown on the download page. Use --headless without a desktop.",
            )
          : portable
            ? tr(
                "将 Windows x64 ZIP 完整解压到新目录，保留 _internal 文件夹。在该目录打开 PowerShell。下方命令使用当前目录中的程序。",
                "Extract the full Windows x64 ZIP into a new folder, including _internal. Open PowerShell in that folder. Commands below use the local executable.",
              )
            : tr(
                "在运行 Agent 的电脑上安装 Windows x64 EXE，勾选添加到 PATH。安装后重新打开 PowerShell 和 Agent。无需另装 Python。",
                "Run the Windows x64 installer on the agent’s computer, add the CLI to PATH and reopen PowerShell and the agent. No separate Python installation is needed.",
              ),
      ),
      topic(
        tr("确认路径和版本", "Check your installation"),
        tr(
          "本指南适用于 CLI 0.3.4。第一条命令应显示版本号。doctor 默认检查本机运行环境，不能证明套餐有效。",
          "These examples target CLI 0.3.4. The first command should print a version. The default doctor checks local prerequisites only. Check plan access separately.",
        ),
        "r0browser --version",
        "r0browser doctor --json",
        "r0browser --help",
      ),
      topic(
        tr("更新 CLI", "Update the CLI"),
        tr(
          "先结束 CLI 任务。安装版用已校验的新版安装程序更新，便携版解压到新目录并切换命令路径。CLI 与管理器可能共用数据目录，请保留环境和内核。",
          "End CLI tasks first. Run the verified installer to update, or extract a portable release into a new directory and switch paths. Preserve profile data and kernels shared with the manager.",
        ),
      ),
    ),
    chapter(
      "docker",
      tr("用 Docker 运行", "Run with Docker"),
      {
        title: tr("准备 Linux x64 镜像", "Get the Linux x64 image"),
        body: tr(
          "在 Linux 或 WSL2 的 Bash 终端中运行以下命令，需有 Docker 权限。镜像内置浏览器内核、CLI、Python SDK 和 Playwright，默认无头运行。先尝试拉取镜像。如果出现 manifest unknown 或找不到标签，改用第二条命令从源码构建同名镜像。两种方式任选一种。",
          "Use Bash on Linux or WSL2 with access to Docker. The image includes the browser engine, CLI, Python SDK and Playwright. It runs headless by default. Try pulling the image first. If the tag is missing or Docker reports manifest unknown, use the second command to build the same image from source instead.",
        ),
        examples: [`docker pull ${image}`, docker.build],
      },
      {
        title: tr("检查 CLI 并试跑网页", "Check the CLI and test a page"),
        body:
          tr(
            "第一条命令离线打印 CLI 版本，无需密钥。第二条命令需要联网。按提示输入 API Key，或直接按回车再输入邮箱和密码。r0btest 会打开示例网页，打印内核版本、验证结果和页面标题，然后退出。",
            "The first command prints the CLI version offline without a key. The second needs internet access. Enter your API key at the prompt, or press Enter and sign in with email and password. r0btest opens a sample page, prints the engine version, verification result and page title, then exits.",
          ) +
          " " +
          (international
            ? tr("请使用国际站凭据。", "Use international site credentials.")
            : tr(
                "请使用国内站凭据。命令会将容器设为简体中文和上海时区。",
                "Use China site credentials. The command sets Simplified Chinese and Shanghai time inside the container.",
              )),
        examples: [`docker run --rm --network=none ${image} r0browser --version`, docker.test],
      },
      {
        title: tr("启动常驻浏览器服务", "Start the browser service"),
        body: tr(
          "在同一个 Bash 终端依次执行。第一条命令会隐藏密钥输入。第二条在前台启动容器，看到 r0browser is up 后保持终端打开。Docker 管理员可以查看容器环境变量，请使用可信主机。CDP 可完全控制浏览器，仅将端口绑定到 127.0.0.1。",
          "Run both commands in the same Bash terminal. The first masks your key as you type. The second starts the container in the foreground. Leave it running when you see r0browser is up. Use a trusted host because Docker administrators can inspect environment variables. Keep the port bound to 127.0.0.1 because CDP grants full browser control.",
        ),
        examples: [
          'read -rsp "R0_API_KEY: " R0_API_KEY && export R0_API_KEY && echo',
          docker.service,
        ],
      },
      {
        title: tr("用 Playwright 连接 CDP", "Connect Playwright over CDP"),
        body: tr(
          "在运行 Docker 的主机上另开一个 Bash 终端。先检查调试端口，再在已激活的 Python 虚拟环境中安装 Playwright 并运行示例。看到 Example Domain 表示连接成功。脚本只关闭示例标签页。",
          "Open another Bash terminal on the Docker host. Check the debugging endpoint, then install Playwright in an active Python virtual environment and run the example. Look for Example Domain in the output. The script closes only the test tab.",
        ),
        examples: [
          "curl -fsS http://127.0.0.1:9222/json/version",
          "python -m pip install playwright",
          `python - <<'PY'
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    page = browser.contexts[0].new_page()
    try:
        page.goto("https://example.com")
        print(page.title())
    finally:
        page.close()
PY`,
        ],
      },
      {
        title: tr("停止容器并清理密钥", "Stop the container and clear the key"),
        body: tr(
          "在第二个终端停止容器。--rm 会在退出后删除容器，保留本地镜像。回到第一个终端执行 unset，清除本次设置的密钥。连接数可能要等租约到期才会更新。",
          "Stop the container from the second terminal. The --rm option removes it on exit and keeps the local image. Return to the first terminal to unset the key. The connection count may take until lease expiry to update.",
        ),
        examples: ["docker stop -t 25 r0browser", "unset R0_API_KEY"],
      },
      {
        title: tr("调整语言、时区和端口", "Change the language, time zone or port"),
        body: tr(
          "仅提供 API Key 时，浏览器使用本地 Linux 模板，默认时区为 Asia/Shanghai。可在启动命令的 -e R0_API_KEY 后追加 -e R0BROWSER_TIMEZONE=Europe/Paris -e R0BROWSER_LANGUAGE=fr-FR。若端口已占用，将映射改为 127.0.0.1:9223:9222，并将宿主机连接地址的端口改为 9223。",
          "With just an API key, the browser uses a local Linux template and defaults to Asia/Shanghai. To customize it, add -e R0BROWSER_TIMEZONE=Europe/Paris -e R0BROWSER_LANGUAGE=fr-FR after -e R0_API_KEY. If the port is busy, map 127.0.0.1:9223:9222 and use port 9223 in both host URLs.",
        ),
        examples: [],
      },
    ),
    chapter(
      "auth",
      tr("密钥与授权", "API key and access"),
      topic(
        tr("临时配置 R0_API_KEY", "Set R0_API_KEY for this terminal"),
        tr(
          "在个人中心或「AI & 自动化」顶部确认套餐有效。先在终端执行下方命令，看到提示后再复制 Key，粘贴并按回车。输入时不会显示明文。请从同一终端启动 Agent，无需邮箱密码。",
          "Check plan expiry in your account or AI & Automation. Run this command first, then copy the key at the prompt, paste it and press Enter. Input is masked. Start your agent from the same terminal. No email or password is needed.",
        ),
        linux ? authCommands.Bash : authCommands.PowerShell,
      ),
      ...(!linux
        ? [
            topic(
              tr("让 Windows 桌面应用也能使用", "Set up a Windows desktop agent"),
              tr(
                "在 Windows 搜索“编辑帐户的环境变量”，在“用户变量”中新建 R0_API_KEY，值填自己的 Key。保存后完全退出并重开 Agent。密钥会保存在当前用户下，共用电脑建议临时配置。",
                "Search for “Edit environment variables for your account” and add R0_API_KEY under User variables. Paste your key as the value, save and restart the agent. This persists the key for the current user. Prefer temporary setup on shared computers.",
              ),
            ),
          ]
        : []),
      topic(
        tr("确认密钥生效", "Verify the key"),
        tr(
          "在 Agent 实际运行的终端检查。source 为 api_key 且 state 为 ready 表示密钥可用。manager 表示使用管理器登录状态。不要把密钥写入聊天、脚本或命令历史。",
          "Check from the agent’s terminal. Look for source = api_key and state = ready. A source of manager means a saved sign-in is being used. Keep keys out of chat, scripts and command history.",
        ),
        authCommands.Desktop,
      ),
      topic(
        tr("初始化与完整检查", "Initialize and run full checks"),
        tr(
          "首次 init 会联网登记设备，按需下载浏览器内核。完整诊断会检查账号、存储、内核和下载目录服务。失败时查看 next 字段。",
          "The first init registers this device online and downloads a kernel if needed. Full diagnostics check account access, storage, the kernel and the download catalog. On failure, inspect next.",
        ),
        "r0browser init --json",
        "r0browser doctor --full --json",
      ),
    ),
    chapter(
      "profiles",
      tr("启动第一个环境", "Start a profile"),
      topic(
        tr("1. 优先复用已有环境", "1. Reuse a profile"),
        tr(
          "从 profiles 数组找到目标环境，复制完整 id。下文的 PROFILE_ID 都要换成这个值。已有环境可直接跳到第 3 步。",
          "Find a profile in the profiles array. Replace PROFILE_ID throughout with its full id. If you have one, skip to step 3.",
        ),
        "r0browser list --json",
      ),
      topic(
        tr("2. 没有环境时再创建", "2. Create only if needed"),
        tr(
          "这条命令会占用一个环境名额。保存返回的 id。示例从空白页开始，--no-geo 跳过自动位置查询。创建时使用 --headless 会保存无窗口设置。",
          "This consumes one profile slot. Save the returned id. Start with a blank page. --no-geo skips location lookup. Adding --headless at creation saves that preference.",
        ),
        "r0browser env create --name CLI-Demo --url about:blank --no-geo --json",
      ),
      topic(
        tr("3. 启动并确认运行状态", "3. Launch and verify"),
        tr(
          "将 PROFILE_ID 换成真实编号。只想本次无窗口运行时在 open 后加 --headless。列表中应出现 running。接下来可连接浏览器，或直接停止环境。",
          "Substitute the real profile ID. Add --headless to open for a single run without a window. Look for running in the list. Next, connect a browser session or stop the profile.",
        ),
        linux ? "r0browser open PROFILE_ID --headless --json" : "r0browser open PROFILE_ID --json",
        "r0browser list --status running --json",
      ),
      topic(
        tr("4. 用完后停止", "4. Stop when finished"),
        tr(
          "stop 关闭浏览器，保留环境和登录数据。若要继续练习浏览器操作，请在练习结束后再停止。",
          "Stop closes the browser and preserves the profile and sign-in data. If you are following the browser examples, wait until you finish them.",
        ),
        "r0browser stop PROFILE_ID --wait",
      ),
    ),
    chapter(
      "agent",
      tr("AI & 自动化", "AI & Automation"),
      topic(
        tr("先让 Agent 自检", "Ask the agent to check access"),
        tr(
          "将下面这段文字交给能执行终端命令的助手。只发送指令，不要发送密钥。",
          "Send the prompt below to an assistant with terminal access. Never include the key.",
        ),
        agentPrompt,
      ),
      topic(
        tr("自动发现命令和参数", "Discover commands and flags"),
        tr(
          "agent 只读检查授权、内核和可用操作。查看 auth.state、runtime.kernel、operations 和 next。0.3.4 提供 4 项环境操作和 10 项浏览器操作。describe 接受点分名称并返回输入要求及示例。",
          "agent reports authorization, kernel and available actions without launching a browser. Inspect auth.state, runtime.kernel, operations and next. Version 0.3.4 offers four profile and ten browser operations. Pass a dotted name to describe for requirements and examples.",
        ),
        "r0browser agent --json",
        "r0browser agent describe browser.click --json",
        "r0browser agent describe browser.fill --json",
      ),
      topic(
        tr("让助手完成第一次操作", "Try a browser task"),
        tr(
          "先准备一个测试环境。连接成功后，管理器的「AI & 自动化」会显示任务。",
          "Prepare a test profile first. The connected task appears in AI & Automation in the manager.",
        ),
        tr(
          "请先运行 r0browser agent --json，确认授权和内核就绪。让我选择已有环境后，打开空白页、读取快照并告诉我网址。不要创建或删除环境，不要输出任何密钥或会话编号。",
          "Run r0browser agent --json to check access and kernel readiness. Ask me to choose an existing profile, open a blank page and report its URL from a snapshot. Never create or delete profiles, print keys or expose session IDs.",
        ),
      ),
    ),
    chapter(
      "browser",
      tr("连接与读取页面", "Connect and inspect"),
      topic(
        tr("连接运行中的环境", "Connect to a running profile"),
        tr(
          "将 PROFILE_ID 换成正在运行的环境 id。保存返回的 session_id 和 task_id。后续命令中的 SESSION_ID 使用 session_id，不要用环境编号。每个环境同时只允许一个控制会话。",
          "Replace PROFILE_ID with a running profile’s id. Keep session_id and task_id. Use session_id for SESSION_ID below, never the profile ID. Each profile has one control session at a time.",
        ),
        "r0browser browser connect PROFILE_ID --json",
      ),
      topic(
        tr("列出标签页与打开示例站点", "List tabs and visit an example"),
        tr(
          "先检查标签页。下面的导航会改变当前页，建议使用空白测试环境。省略 --tab-index 时使用当前活动页，索引从 0 开始。导航支持公网 HTTP、HTTPS 和 about:blank。",
          "Check the tabs first. Navigation replaces the target page, so use a blank test profile. Omit --tab-index for the active tab. Indexes start at zero. Navigation supports public HTTP, HTTPS and about:blank.",
        ),
        "r0browser browser tabs --session SESSION_ID --json",
        "r0browser browser navigate --session SESSION_ID --url https://example.com --json",
      ),
      topic(
        tr("读取快照、正文与截图", "Read a snapshot, text or screenshot"),
        tr(
          "快照含网址、标题、可见文字和可交互元素。extract-text 只取文字。截图结果包含 PNG 数据，去掉 --full-page 则只截当前视口。截图和快照可能包含隐私，请按需分享。",
          "A snapshot returns the URL, title, visible text and interactive elements. extract-text returns text. Screenshots contain PNG data. Omit --full-page to capture the viewport. Review output for private data before sharing.",
        ),
        "r0browser browser snapshot --session SESSION_ID --json",
        "r0browser browser extract-text --session SESSION_ID --tab-index 0 --json",
        "r0browser browser screenshot --session SESSION_ID --full-page --json",
      ),
    ),
    chapter(
      "actions",
      tr("点击与填写表单", "Click and fill forms"),
      topic(
        tr("根据快照定位元素", "Choose an element from the snapshot"),
        tr(
          "以下为独立示例，示例站点不包含这些表单。把 CSS 选择器、文字或标签替换为目标页实际值。执行会改变数据的操作前，先确认页面与目标。",
          "These are independent examples. The example site does not contain these controls. Replace CSS selectors, text or labels with values from your own page. Verify the target before making changes.",
        ),
        'r0browser browser click --session SESSION_ID --text "Details" --exact --json',
        'r0browser browser click --session SESSION_ID --selector "#next" --json',
      ),
      topic(
        tr("填写输入框", "Fill an input"),
        tr(
          "可以用 --label 或 --selector。--value 只适合非敏感示例。敏感值由调用程序通过标准输入传入 --value-stdin，不能同时指定 --value。",
          "Use --label or --selector. Reserve --value for non-sensitive text. Send sensitive input from your application through stdin with --value-stdin. Do not set both flags.",
        ),
        'r0browser browser fill --session SESSION_ID --label "Search" --value "demo" --json',
        'r0browser browser fill --session SESSION_ID --selector "#query" --value-stdin --json',
      ),
      topic(
        tr("选择选项和按键", "Select an option and press a key"),
        tr(
          "select 的 --value 对应下拉选项的实际值。按键可指定目标。操作后重新读取快照，确认变化再继续。",
          "Use the option’s value for select. You can target a key press at a specific control. Read another snapshot to verify the result.",
        ),
        'r0browser browser select --session SESSION_ID --selector "#country" --value US --json',
        "r0browser browser press-key --session SESSION_ID --key Tab --json",
      ),
    ),

    chapter(
      "handoff",
      tr("暂停、接管与移交", "Pause and hand off"),
      topic(
        tr("手动处理页面", "Take control of a page"),
        tr(
          "在管理器的「AI & 自动化 → 浏览器任务」找到对应环境。点「暂停」让 Agent 等待，或点「手动接管」自行操作。当前命令执行完才会生效。完成后点「继续」，让原对话重新读取快照。",
          "Find the profile under AI & Automation → Browser tasks. Pause the agent or take over to work in the page yourself. Changes take effect after the current action. Choose Continue when done and request a fresh snapshot.",
        ),
      ),
      topic(
        tr("把任务交给新对话", "Move the task to another conversation"),
        tr(
          "在管理器点「允许移交」。新对话须在同一台机器上使用相同的 Key、服务模式和数据目录。将 TASK_ID 换成任务编号，恢复后用新的 session_id 读取快照。旧会话随即失效。",
          "Choose Allow handoff. The new conversation must use the same computer, key, service mode and data directory. Replace TASK_ID with the task ID. Take a snapshot with the new session_id. The old session is invalidated.",
        ),
        "r0browser task resume TASK_ID --json",
      ),
      topic(
        tr("只结束控制，或一并关闭浏览器", "End control or close the browser"),
        tr(
          "「结束任务」保留浏览器窗口。会话空闲 15 分钟后过期，需要重新连接。要关闭环境并释放运行名额，先保存工作，再执行 stop。",
          "End task leaves the browser open. Reconnect after 15 minutes of inactivity. To close the profile and release the running slot, save your work and use stop.",
        ),
        "r0browser stop PROFILE_ID --wait --json",
      ),
    ),
    chapter(
      "manage",
      tr("环境管理与迁移", "Manage and move profiles"),
      topic(
        tr("按关键词或分组查找", "Search and filter"),
        tr(
          "list 是 env list 的简写。将 Demo 换成分组名或搜索词，查看详情时指定环境 id。",
          "list is short for env list. Replace Demo with a group name or search term. Use the profile ID to see details.",
        ),
        "r0browser list --search Demo --json",
        "r0browser list --group Demo --stats",
        "r0browser env show PROFILE_ID --json",
      ),
      topic(
        tr("修改备注并重新启动", "Edit a note and restart"),
        tr(
          "先停止环境并等待完成。修改后按保存的配置启动，再用 list 核对结果。",
          "Stop the profile and wait for completion. Edit the note, start with the saved settings and check the result with list.",
        ),
        "r0browser stop PROFILE_ID --wait",
        'r0browser env edit PROFILE_ID --note "QA"',
        "r0browser start PROFILE_ID --wait",
      ),
      topic(
        tr("导出配置、导入或复制", "Export, import or copy"),
        tr(
          "导出后记录文件路径。导出文件不含 Cookie 和代理密码，但可能包含网址、位置和用户名。将 FILE 换成该路径。导入和复制都会新增环境，确认名额后按需选一条。导入后检查 created 和 failed。",
          "Record the export path. Exports exclude cookies and proxy passwords but may include URLs, locations and usernames. Replace FILE with the path. Import and copy each create profiles. Check quota first and choose one. Inspect created and failed after import.",
        ),
        "r0browser env export --ids PROFILE_ID --json",
        'r0browser env import "FILE"',
        "r0browser env copy PROFILE_ID",
      ),
      topic(
        tr("检测与删除前的检查", "Before testing or deleting"),
        tr(
          "env check 会将现有标签页导航到检测站点，只在专用测试环境使用。删除前先停止环境，核对名称与编号。以下命令只显示参数。",
          "env check navigates an existing tab to test sites. Use a dedicated profile. Stop the profile and verify its name and ID before deletion. These commands only show help.",
        ),
        "r0browser env check --help",
        "r0browser env delete --help",
      ),
    ),
    chapter(
      "network",
      tr("分组与代理", "Groups and proxies"),
      topic(
        tr("创建和重命名分组", "Create or rename a group"),
        tr(
          "第一次创建 Demo 后从列表复制分组编号，替换 GROUP_ID。已有分组可以跳过创建。",
          "Create Demo once, then replace GROUP_ID with its ID from the list. Skip creation if the group exists.",
        ),
        "r0browser group add Demo",
        "r0browser group list --json",
        "r0browser group rename GROUP_ID Demo-QA",
      ),
      topic(
        tr("查看和检查代理", "Inspect and test proxies"),
        tr(
          "list 查看已保存的代理，sites 查看可用检测站点。先用帮助确认参数，添加配置后再检查连通性。只使用获准的代理，避免将含密码的地址写进命令。",
          "Use list for saved proxies and sites for available test destinations. Check the flags, then save and test separately. Only use authorized proxies. Keep passwords out of command arguments.",
        ),
        "r0browser proxy list",
        "r0browser proxy sites",
        "r0browser proxy add --help",
        "r0browser proxy check --help",
      ),
    ),
    chapter(
      "maintenance",
      tr("内核、日志与账号", "Kernel, logs and account"),
      topic(
        tr("检查内核版本", "Inspect browser kernels"),
        tr(
          "list 列出本机内核，check 检查在线目录。需要安装时用 install 获取推荐稳定版，或用 update 获取最新稳定版。它们只更新浏览器内核。",
          "list shows local kernels. check reads the online catalog. Use install for the recommended stable kernel or update for the latest stable one. These commands only update the browser kernel.",
        ),
        "r0browser kernel list",
        "r0browser kernel check",
        "r0browser install --print-path",
        "r0browser update --help",
      ),
      topic(
        tr("桌面管理器与 CLI 版本", "Desktop and CLI versions"),
        tr(
          "client 查询桌面管理器及更新。CLI 自身版本通过 --version 查看。",
          "Use client to check desktop updates. Use --version for the CLI itself.",
        ),
        "r0browser client status",
        "r0browser client check",
        "r0browser --version",
      ),
      topic(
        tr("查看日志和缓存", "Inspect logs and cache"),
        tr(
          "查看最近 10 条记录和缓存占用。--dry-run 只预览候选项。分享日志前请移除个人信息、密钥和会话标识。",
          "Review the ten latest events and cache size. --dry-run previews candidates. Remove personal details, keys and session identifiers before sharing logs.",
        ),
        "r0browser log list --limit 10",
        "r0browser cache size",
        "r0browser cache clean --dry-run",
      ),
      topic(
        tr("账号和套餐", "Account and plan"),
        tr(
          "status 与 info 等价。--quick 适合检查本机状态。Key 授权请以 auth status 的 expires_at 和 instance_limit 为准。部分账号与费用操作需要管理器登录，购买和扩容前请核对账号。",
          "status and info are aliases. Use --quick for local state. For key access check expires_at and instance_limit in auth status. Some account and billing actions need a manager sign-in. Verify the account before purchasing.",
        ),
        "r0browser status --quick --json",
        "r0browser account --help",
        "r0browser billing --help",
        "r0browser expansion --help",
      ),
    ),
    chapter(
      "scripts",
      tr("脚本与 JSON 输出", "Scripting and JSON"),
      topic(
        tr("读取授权和内核状态", "Read access and kernel status"),
        tr(
          "为命令添加 --json，按 UTF-8 读取标准输出。先检查进程退出码，再检查业务状态。以下脚本只读，输出两个状态。两项均为 ready 时再继续。",
          "Add --json and read stdout as UTF-8. Check the exit code and then the reported states. This read-only script prints two states. Continue only if both are ready.",
        ) + (linux ? tr(" 此 Bash 示例需要 jq。", " This Bash example requires jq.") : ""),
        linux
          ? "output=$(r0browser agent --json) && jq -r '.auth.state, .runtime.kernel' <<< \"$output\""
          : '$raw = r0browser agent --json\nif ($LASTEXITCODE -ne 0) { throw "CLI error" }\n$result = $raw | ConvertFrom-Json\n$result.auth.state\n$result.runtime.kernel',
      ),
      topic(
        tr("退出码与错误信息", "Exit codes and errors"),
        tr(
          "0 表示命令已执行，1 常见于运行或诊断失败，2 表示参数用法错误，130 表示用户中断。失败时同时读取标准错误中的 code、error、next 等字段。agent 返回的 schema_version 用于识别输出格式。",
          "0 means the command ran, 1 indicates an execution or diagnostic failure, 2 a usage error and 130 an interruption. Check stderr for code, error and next when available. Use schema_version to identify the agent response format.",
        ),
      ),
      topic(
        tr("按层级查阅参数", "Explore help"),
        tr(
          "先查命令组，再查子命令。把 --lang zh 或 --lang en 放在命令组前切换语言。",
          "Check the group first and the subcommand second. Put --lang zh or --lang en before the group to select a language.",
        ),
        english ? "r0browser --lang en --help" : "r0browser --lang zh --help",
        "r0browser env --help",
        "r0browser env create --help",
        "r0browser browser --help",
      ),
    ),
    chapter(
      "troubleshooting",
      tr("常见问题与错误码", "Troubleshooting"),
      topic(
        tr("找不到命令或版本过旧", "Command missing or out of date"),
        tr(
          "检查实际执行路径。安装版重开终端并核对 PATH。ZIP 版先进入解压目录。若不支持 agent，检查是否有旧版命令排在前面。",
          "Check the executable path. Reopen the terminal and check PATH after installation. For ZIP, enter the extracted folder first. If agent is unavailable, look for an older executable earlier in PATH.",
        ),
        linux
          ? "command -v r0browser"
          : portable
            ? "Get-Command .\\r0browser.exe"
            : "Get-Command r0browser -All",
      ),
      topic(
        "AUTH_REQUIRED · API_KEY_INVALID",
        tr(
          "检查实际运行 Agent 的进程是否继承了 R0_API_KEY。回个人中心重新复制，避免多余空格。重启 Agent 后再查授权。",
          "Ensure the agent process inherited R0_API_KEY. Copy it again from your account without extra whitespace. Restart the agent and check authorization.",
        ),
        authCommands.Desktop,
      ),
      topic(
        "KEY_OR_PLAN_INACTIVE · DEVICE_REVOKED",
        tr(
          "在个人中心检查密钥、套餐有效期和设备状态。处理后重新执行 init。遇到 RATE_LIMITED 请等待一分钟再试。",
          "Check your key, plan expiry and devices in your account. Run init after resolving the issue. For RATE_LIMITED wait a minute before checking again.",
        ),
      ),
      topic(
        "ACCOUNT_MISMATCH · OWNER_CONFIRMATION_REQUIRED",
        tr(
          "密钥与本地目录的账号需一致。用原账号登录管理器确认归属。切换账号时用独立的 CLEARCOTE_MANAGER_DATA 目录，不要删除原数据。",
          "The key must match the account that owns the data. Sign in as the owner in the manager. Use a separate CLEARCOTE_MANAGER_DATA directory when switching accounts. Keep the original data.",
        ),
      ),
      topic(
        tr("管理器看不到环境或任务", "Missing profiles or tasks in the manager"),
        tr(
          "核对机器、服务模式和数据目录。Windows 默认目录是 %APPDATA%\\r0browser，Linux 默认是 ~/.local/share/r0browser，设置 XDG_DATA_HOME 后会改用该目录下的 r0browser。源码管理器可能另用工作目录。",
          "Check the machine, service mode and data directory. Defaults are %APPDATA%\\r0browser on Windows and ~/.local/share/r0browser on Linux, or r0browser under XDG_DATA_HOME if set. Source builds may use a separate directory.",
        ),
      ),
      topic(
        "PROFILE_BUSY · TASK_PAUSED · HANDOFF_REQUIRED",
        tr(
          "先查看「浏览器任务」。等待当前操作结束，由原操作者继续、结束或允许移交。新对话获得允许后再用 task resume。",
          "Check Browser tasks first. Wait for the current action. Ask the original operator to continue, end or allow a handoff before using task resume.",
        ),
      ),
      topic(
        "SESSION_EXPIRED · RESULT_UNKNOWN",
        tr(
          "会话过期后用 browser connect 重新连接。结果不明时先核对页面、订单或记录，避免重复提交。",
          "Reconnect with browser connect if the session expired. For unknown results inspect the page, order or records before attempting another submission.",
        ),
      ),
      topic(
        "CONFIRMATION_REQUIRED",
        tr(
          "先核对操作对象及影响，交给操作者确认。不要为跳过确认而自动添加 --yes。",
          "Verify the target and impact with the operator. Avoid automatically adding --yes to skip confirmation.",
        ),
      ),
      topic(
        tr("内核下载失败或启动超时", "Kernel download or startup timeout"),
        tr(
          "先用完整诊断区分账号、存储和网络问题。首次下载较慢时，可以给 init 预留 600 秒。无桌面服务器启动环境时加 --headless。",
          "Use full diagnostics to distinguish account, storage and network issues. Allow 600 seconds for a slow initial download. On servers without a desktop, start with --headless.",
        ),
        "r0browser doctor --full --json",
        "r0browser init --timeout 600",
      ),
    ),
  ];
}
