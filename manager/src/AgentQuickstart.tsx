import { useInternational, useWebsite } from "./region";
import { useLayoutEffect, useRef, useState } from "react";
import { ArrowUpRight, BookOpen, Check, Clipboard, Rocket, X } from "lucide-react";
import { dateLocale, t } from "./i18n";
import CliManual from "./cli-guide/CliManual";
import { authCommands as commands, type Platform } from "./cli-guide/manual";

type Props = {
  copy: (value: string) => Promise<boolean>;
};

function Snippet({
  value,
  label,
  copy,
  prompt = false,
}: Props & { value: string; label: string; prompt?: boolean }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className={prompt ? "agent-snippet agent-example" : "agent-snippet"}>
      {prompt ? <span>{value}</span> : <code>{value.replace("; r0browser", ";\nr0browser")}</code>}
      <button
        type="button"
        className={prompt ? "primary" : "secondary"}
        onClick={async () => {
          if (await copy(value)) {
            setCopied(true);
            window.setTimeout(() => setCopied(false), 2000);
          }
        }}
      >
        {copied ? <Check size={15} /> : <Clipboard size={15} />}
        {copied ? t("已复制") : label}
      </button>
    </div>
  );
}

function GuideDialog({
  initial,
  prompt,
  close,
}: {
  initial: Platform;
  prompt: string;
  close: () => void;
}) {
  const website = useWebsite();
  const international = useInternational();
  const [platform, setPlatform] = useState(initial);
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      className="cli-guide-dialog"
      aria-labelledby="cli-guide-title"
      ref={dialog}
      onClose={close}
    >
      <div className="cli-guide-head">
        <h2 id="cli-guide-title">
          <BookOpen size={19} />
          {t("CLI 使用文档")}
        </h2>
        <button type="button" aria-label={t("关闭")} onClick={() => dialog.current?.close()}>
          <X size={19} />
        </button>
      </div>
      <div className="cli-guide-scroll">
        <CliManual
          international={international}
          english={dateLocale() === "en-US"}
          platform={platform}
          onPlatformChange={setPlatform}
          agentPrompt={prompt}
          installation={
            <a
              className="agent-docs"
              href={website + "/download#cli-install"}
              target="_blank"
              rel="noreferrer"
            >
              {t("下载 CLI")} <ArrowUpRight size={14} />
            </a>
          }
        />
      </div>
    </dialog>
  );
}

export default function AgentQuickstart({ copy, prompt }: Props & { prompt: string }) {
  const website = useWebsite();
  const [reading, setReading] = useState(false);
  const [shell, setShell] = useState<keyof typeof commands>(
    navigator.platform.startsWith("Win") ? "Desktop" : "Bash",
  );
  const [browser, setBrowser] = useState(false);
  const desktop = shell === "Desktop";
  const example = browser
    ? t(
        "用 r0browser agent --json 检查授权和内核。就绪后，先让我选择一个已有环境，再打开空白页，读取页面快照并告诉我当前网址。不要创建环境或输出密钥。",
      )
    : t(
        "请运行 r0browser agent --json，只告诉我授权和内核是否就绪，以及支持多少项浏览器操作。不要输出密钥。",
      );

  return (
    <article className="agent-panel agent-start">
      <header>
        <h2>
          <Rocket size={18} />
          {t("快速开始")}
        </h2>
        <button
          type="button"
          className="secondary agent-open-guide"
          onClick={() => setReading(true)}
        >
          <BookOpen size={15} /> {t("CLI 使用文档")}
        </button>
        <div className="agent-choice" role="group" aria-label={t("选择使用方式")}>
          {(["Desktop", "PowerShell", "Bash"] as const).map((name) => (
            <button key={name} aria-pressed={shell === name} onClick={() => setShell(name)}>
              {name === "Desktop" ? t("Windows 桌面") : name === "Bash" ? "Linux · Bash" : name}
            </button>
          ))}
        </div>
      </header>
      {reading && (
        <GuideDialog
          initial={shell === "Bash" ? "linux" : "setup"}
          prompt={prompt}
          close={() => setReading(false)}
        />
      )}
      <ol className="agent-steps">
        <li>
          <div className="agent-step-title">
            <h3>{shell === "Bash" ? t("安装 CLI") : t("确认 CLI 可用")}</h3>
            <a
              href={website + "/download#cli-install"}
              target="_blank"
              rel="noreferrer"
            >
              {t("下载 CLI")} <ArrowUpRight size={14} />
            </a>
          </div>
          <p>
            {shell === "Bash"
              ? t("在运行 Agent 的电脑上按下载页说明安装 Linux 版 CLI，然后重新打开 Bash。")
              : t(
                  "新版 Windows 管理器会自动安装 CLI 并添加到 PATH。若 Agent 在另一台电脑上运行，请在那台电脑上检查或安装 CLI。",
                )}
            {!desktop && t("打开新终端，运行 r0browser --version，看到版本号即可继续。")}
          </p>
        </li>
        <li>
          <h3>{desktop ? t("添加用户变量") : t("在终端配置 API Key")}</h3>
          <p>
            {desktop
              ? t(
                  "在 Windows 搜索“编辑帐户的环境变量”。在“用户变量”中新建 R0_API_KEY，值填上方复制的 Key。保存后，打开新的 PowerShell 运行下方命令。",
                )
              : t(
                  "先运行下方命令。出现 R0_API_KEY 提示后，复制上方密钥，粘贴到终端并按回车。输入时不会显示密钥。",
                )}
          </p>
          <Snippet key={shell} value={commands[shell]} copy={copy} label={t("复制命令")} />
          <p className="agent-result">
            {desktop
              ? t(
                  "看到 api_key 和 ready 即可继续。此设置保存在当前 Windows 用户下，共用电脑建议选 PowerShell 临时配置。",
                )
              : t("看到 api_key 和 ready 表示授权成功。密钥仅在当前终端及从这里启动的应用中生效。")}
          </p>
        </li>
        <li>
          <div className="agent-step-title">
            <h3>{t("试运行第一个任务")}</h3>
            <div className="agent-choice" role="group" aria-label={t("选择示例")}>
              <button aria-pressed={!browser} onClick={() => setBrowser(false)}>
                {t("检查连接")}
              </button>
              <button aria-pressed={browser} onClick={() => setBrowser(true)}>
                {t("操作浏览器")}
              </button>
            </div>
          </div>
          <p>
            {browser && t("首次使用先运行 r0browser init --json 准备内核。")}
            {desktop
              ? t("完全退出并重新打开 Agent，发送下方指令。不要把密钥发到聊天中。")
              : t("从同一终端启动 Agent，把下面的指令发给它。切勿把密钥发到聊天中。")}
          </p>
          <Snippet key={example} value={example} copy={copy} label={t("复制 Agent 指令")} prompt />
          <p className="agent-result">
            {browser
              ? t("成功后会返回 about:blank。连接中的任务会出现在「浏览器任务」里。")
              : t("Agent 会回复授权状态、内核状态和操作数量。检查连接不会启动浏览器。")}
          </p>
        </li>
      </ol>
    </article>
  );
}
