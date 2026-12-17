import { useEffect, useMemo, useState } from "react";
import { Bot, Copy, FileText, RefreshCw, ShieldCheck } from "lucide-react";
import { t as tr } from "./i18n";

type McpConfig = {
  url: string;
  token: string;
  header_name: string;
  session_ttl_seconds: number;
  tools: string[];
  tool_definitions: Array<{
    name: string;
    description: string;
    inputSchema: Record<string, unknown>;
  }>;
  config: Record<string, unknown>;
  skill_markdown: string;
};

async function request(path: string, body?: unknown): Promise<McpConfig> {
  const response = await fetch(
    path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || tr("请求失败"));
  return data;
}

async function copy(value: string) {
  await navigator.clipboard.writeText(value);
}

export default function McpPanel({
  onNotify,
}: {
  onNotify: (message: string, bad?: boolean) => void;
}) {
  const [config, setConfig] = useState<McpConfig | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setBusy(true);
    try {
      setConfig(await request("/api/mcp/config"));
    } catch (error) {
      onNotify(error instanceof Error ? error.message : String(error), true);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    void load();
  }, []);

  const copiedConfig = useMemo(
    () => (config ? JSON.stringify(config.config, null, 2) : ""),
    [config],
  );
  const tokenEnvironment = "R0_MANAGER_MCP_TOKEN";
  const tokenCommand = useMemo(
    () => (config ? `$env:${tokenEnvironment} = "${config.token}"` : ""),
    [config],
  );
  const codexConfig = useMemo(
    () =>
      config
        ? `[mcp_servers.r0browser-manager]\nurl = "${config.url}"\nhttp_headers = { "${config.header_name}" = "${config.token}" }\ndefault_tools_approval_mode = "writes"`
        : "",
    [config],
  );
  const claudeCommand = useMemo(
    () =>
      config
        ? `claude mcp add-json --scope user r0browser-manager '{"type":"http","url":"${config.url}","headers":{"${config.header_name}":"${config.token}"}}'\nclaude mcp list`
        : "",
    [config],
  );
  const exampleConfig = useMemo(
    () =>
      config
        ? JSON.stringify(
            {
              mcpServers: {
                "r0browser-manager": {
                  url: config.url,
                  headers: { [config.header_name]: config.token },
                },
              },
            },
            null,
            2,
          )
        : "",
    [config],
  );

  const copyValue = async (value: string, message: string) => {
    try {
      await copy(value);
      onNotify(message);
    } catch {
      onNotify(tr("无法复制到剪贴板，请手动复制。"), true);
    }
  };
  const rotate = async () => {
    if (!window.confirm(tr("重新生成 MCP 令牌会立即断开已接入的 AI 客户端，是否继续？"))) return;
    setBusy(true);
    try {
      const next = await request("/api/mcp/token/rotate", {});
      setConfig(next);
      onNotify(tr("MCP 本地令牌已重新生成。"));
    } catch (error) {
      onNotify(error instanceof Error ? error.message : String(error), true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mcp-page">
      <section className="panel mcp-hero">
        <div className="mcp-hero-icon">
          <Bot size={25} />
        </div>
        <div>
          <span className="eyebrow">LOCAL AI AUTOMATION</span>
          <h2>{tr("AI MCP 接入")}</h2>
          <p>
            {tr(
              "让 Codex、Claude、Cursor 等 AI 在本机安全地管理环境并操作已打开的浏览器。浏览器内核不需要任何改动。",
            )}
          </p>
        </div>
      </section>

      <section className="panel mcp-card">
        <div className="panel-heading">
          <div>
            <h2>{tr("连接信息")}</h2>
            <p>{tr("仅监听本机回环地址；AI 操作经管理器连接 CDP，不会暴露 CDP 地址。")}</p>
          </div>
          <span className="mcp-local">
            <ShieldCheck size={15} />
            LOCAL ONLY
          </span>
        </div>
        {!config ? (
          <p className="mcp-loading">{busy ? tr("正在读取…") : tr("暂时无法读取 MCP 配置。")}</p>
        ) : (
          <div className="mcp-details">
            <div>
              <span>{tr("MCP 地址")}</span>
              <code>{config.url}</code>
              <button
                className="secondary"
                onClick={() => copyValue(config.url, tr("MCP 地址已复制。"))}
              >
                <Copy size={14} />
                {tr("复制")}
              </button>
            </div>
            <div>
              <span>r0-api-key</span>
              <code className="mcp-secret">{config.token}</code>
              <button
                className="secondary"
                onClick={() => copyValue(config.token, tr("MCP 本地令牌已复制。"))}
              >
                <Copy size={14} />
                {tr("复制令牌")}
              </button>
            </div>
            <div>
              <span>{tr("浏览器会话")}</span>
              <strong>
                {tr(
                  "每次 browser_connect 都会创建独立会话，空闲 {0} 分钟后失效。",
                  Math.floor(config.session_ttl_seconds / 60),
                )}
              </strong>
            </div>
          </div>
        )}
        <div className="mcp-actions">
          <button
            className="primary"
            disabled={!config || busy}
            onClick={() => copyValue(copiedConfig, tr("MCP 配置已复制，可粘贴到 AI 客户端。"))}
          >
            <Copy size={15} />
            {tr("复制 MCP 配置")}
          </button>
          <button className="secondary" disabled={!config || busy} onClick={rotate}>
            <RefreshCw size={15} />
            {tr("重新生成令牌")}
          </button>
        </div>
      </section>

      <section className="panel mcp-card">
        <div className="panel-heading">
          <div>
            <h2>{tr("接入方式")}</h2>
            <p>
              {tr(
                "在支持自定义 MCP Server 的 AI 客户端中粘贴配置，然后先让 AI 调用 profile_list 验证连接。",
              )}
            </p>
          </div>
        </div>
        <pre className="mcp-code">{exampleConfig}</pre>
        <p className="mcp-note">
          <ShieldCheck size={15} />
          {tr(
            "以上配置已包含当前本机的明文 r0-api-key，可直接复制使用。请勿提交到代码仓库或发送给不可信的人。",
          )}
        </p>
      </section>

      <section className="panel mcp-card">
        <div className="panel-heading">
          <div>
            <h2>
              <FileText size={17} />
              {tr("通用 Agent Skill")}
            </h2>
            <p>
              {tr(
                "复制下面完整的 SKILL.md 给任意支持工具调用的 Agent，它就能了解连接方式、标准流程、工具用途和全部参数。",
              )}
            </p>
          </div>
          <button
            className="primary"
            disabled={!config || busy}
            onClick={() => copyValue(config?.skill_markdown || "", tr("完整 Agent Skill 已复制。"))}
          >
            <Copy size={15} />
            {tr("复制完整 Skill")}
          </button>
        </div>
        {!config ? (
          <p className="mcp-loading">{tr("正在读取…")}</p>
        ) : (
          <pre className="mcp-code mcp-skill-code">{config.skill_markdown}</pre>
        )}
        <p className="mcp-note">
          <ShieldCheck size={15} />
          {tr(
            "Skill 中包含当前明文 r0-api-key，只能交给在本机运行且受信任的 Agent。重新生成令牌后需要重新复制。",
          )}
        </p>
      </section>

      <section className="panel mcp-card">
        <div className="panel-heading">
          <div>
            <h2>{tr("Codex / Claude Code 接入示例")}</h2>
            <p>
              {tr(
                "以下示例只适用于与管理器运行在同一台电脑上的本地 Codex 或 Claude Code；网页端或云端任务无法访问 127.0.0.1。",
              )}
            </p>
          </div>
        </div>
        {!config ? (
          <p className="mcp-loading">{tr("正在读取…")}</p>
        ) : (
          <div className="mcp-client-setup">
            <div className="mcp-client-grid">
              <article className="mcp-client-card">
                <div className="mcp-client-title">
                  <span>CODEX</span>
                  <div>
                    <h3>{tr("Codex")}</h3>
                    <p>
                      {tr(
                        "将以下内容添加到 ~/.codex/config.toml；Codex CLI 与桌面 IDE 扩展都读取此配置。",
                      )}
                    </p>
                  </div>
                </div>
                <pre className="mcp-command">{codexConfig}</pre>
                <button
                  className="secondary"
                  onClick={() => copyValue(codexConfig, tr("含令牌的 Codex 配置已复制。"))}
                >
                  <Copy size={14} />
                  {tr("复制含令牌的 Codex 配置")}
                </button>
                <p className="mcp-client-finish">
                  {tr(
                    "重启 Codex 后在 /mcp 中确认 r0browser-manager 已连接。此方式会将令牌写入本机配置，请勿提交该文件。",
                  )}
                </p>
              </article>
              <article className="mcp-client-card">
                <div className="mcp-client-title">
                  <span>CLAUDE</span>
                  <div>
                    <h3>{tr("Claude Code")}</h3>
                    <p>{tr("在同一个 PowerShell 中先设置令牌，再将服务添加到用户范围。")}</p>
                  </div>
                </div>
                <div className="mcp-token-step">
                  <div>
                    <span className="mcp-step-number">1</span>
                    <strong>{tr("设置当前终端的本地令牌")}</strong>
                  </div>
                  <pre className="mcp-command">{tokenCommand}</pre>
                  <button
                    className="secondary"
                    onClick={() => copyValue(tokenCommand, tr("PowerShell 令牌命令已复制。"))}
                  >
                    <Copy size={14} />
                    {tr("复制 PowerShell 令牌命令")}
                  </button>
                  <p>{tr("令牌只保留在当前 PowerShell 会话；关闭该终端后自动失效。")}</p>
                </div>
                <div className="mcp-client-step">
                  <span className="mcp-step-number">2</span>
                  <strong>{tr("添加 Claude Code MCP 服务")}</strong>
                </div>
                <pre className="mcp-command">{claudeCommand}</pre>
                <button
                  className="secondary"
                  onClick={() => copyValue(claudeCommand, tr("Claude Code 命令已复制。"))}
                >
                  <Copy size={14} />
                  {tr("复制 Claude Code 命令")}
                </button>
                <p className="mcp-client-finish">
                  {tr("重启 Claude Code 后执行 /mcp；出现 r0browser-manager 即表示接入完成。")}
                </p>
              </article>
            </div>
          </div>
        )}
      </section>

      <section className="panel mcp-card">
        <div className="panel-heading">
          <div>
            <h2>{tr("AI 可调用的操作")}</h2>
            <p>{tr("先打开环境，再创建浏览器会话；后续页面操作必须携带该会话 ID。")}</p>
          </div>
        </div>
        <div className="mcp-flow">
          <code>profile_open</code>
          <span>→</span>
          <code>browser_connect</code>
          <span>→</span>
          <code>browser_snapshot</code>
          <span>→</span>
          <code>browser_click / browser_fill</code>
        </div>
        <div className="mcp-tools">
          {(
            config?.tools || [
              "profile_list",
              "profile_create",
              "profile_open",
              "profile_close",
              "browser_connect",
              "browser_navigate",
              "browser_snapshot",
              "browser_click",
              "browser_fill",
              "browser_select",
              "browser_press_key",
              "browser_extract_text",
              "browser_screenshot",
              "browser_tabs",
            ]
          ).map((tool) => (
            <code key={tool}>{tool}</code>
          ))}
        </div>
      </section>
    </div>
  );
}
