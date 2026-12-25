import { useCallback, useEffect, useState, useRef } from "react";
import {
  ArrowUpRight,
  Clipboard,
  Download,
  RefreshCw,
  Terminal,
} from "lucide-react";
import { t } from "./i18n";
import "./agent-workbench.css";

const instruction =
  "用 R0Browser 操作浏览器。先运行 r0browser agent --json 检查授权与能力，按需运行 r0browser agent describe 操作名 --json 查询参数。优先复用我指定的环境，不要输出密钥。创建环境、付款、发布或删除前先向我确认。";
type Status = {
  cli_installed: boolean;
  cli_version: string;
  compatible: boolean;
  auth: "manager" | "api_key" | "mismatch";
  kernel_version: string;
};
type Task = {
  task_id: string;
  profile_id: string;
  state: "active" | "paused" | "manual" | "handoff";
  last_action: string;
  updated_at: number;
};
type Control = "pause" | "continue" | "takeover" | "handoff" | "end";
const labels = {
  active: "执行中",
  paused: "已暂停",
  manual: "已接管",
  handoff: "待移交",
};
const actions = {
  pause: "暂停",
  continue: "继续",
  takeover: "手动接管",
  handoff: "允许移交",
  end: "结束任务",
};

async function request<T>(path: string, body?: object): Promise<T> {
  const res = await fetch("/api/agent/" + path, {
    cache: "no-store",
    ...(body && {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-R0-Client": "manager" },
      body: JSON.stringify(body),
    }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || t("请求失败"));
  return data;
}

export default function AgentWorkbench({
  onNotify,
}: {
  onNotify: (message: string, bad?: boolean) => void;
}) {
  const [status, setStatus] = useState<Status>();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [checking, setChecking] = useState(false);
  const [setup, setSetup] = useState(false);
  const prompt = t(instruction);
  const notify = useRef(onNotify);
  notify.current = onNotify;
  const refresh = useCallback(async () => {
    setChecking(true);
    try {
      setStatus(await request<Status>("status"));
    } catch {
      setStatus(undefined);
      notify.current(t("无法检测本机 CLI，请在终端运行自检命令。"), true);
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    let disposed = false;
    let timer: number;
    async function poll() {
      try {
        const result = await request<{ tasks: Task[] }>("tasks");
        if (!disposed) {
          setTasks(result.tasks);
          setError("");
        }
      } catch {
        if (!disposed) {
          setTasks([]);
          setError(t("暂时无法读取任务，请检查账号和 R0_API_KEY 是否一致。"));
        }
      } finally {
        if (!disposed) timer = window.setTimeout(poll, 4000);
      }
    }
    if (!busy) void poll();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
    };
  }, [busy]);

  async function change(task: Task, action: Control) {
    if (
      action === "handoff" &&
      !window.confirm(
        t("允许同一台机器上使用相同 Key 的新对话接管任务？原会话将停止操作。"),
      )
    )
      return;
    setBusy(true);
    try {
      await request("tasks", { action, task_id: task.task_id });
    } catch {
      onNotify(t("任务状态已变化，请刷新后重试。"), true);
    } finally {
      setBusy(false);
    }
  }
  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      onNotify(t("已复制"));
    } catch {
      onNotify(t("复制失败，请手动选择并复制"), true);
    }
  }
  function exportSkill() {
    const text =
      "---\nname: r0browser\ndescription: Operate a browser through the local R0Browser CLI.\n---\n\n" +
      prompt +
      "\n";
    const url = URL.createObjectURL(
      new Blob([text], { type: "text/markdown;charset=utf-8" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = "SKILL.md";
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  }
  const install = status && !status.compatible;
  const configure = status && !install && status.auth !== "api_key";
  return (
    <section className="agent-workbench">
      <article className="agent-panel">
        <header>
          <h2>
            <Terminal size={18} />
            {t("本机运行环境")}
          </h2>
          <button className="secondary" disabled={checking} onClick={refresh}>
            <RefreshCw size={14} />
            {t("重新检测")}
          </button>
        </header>
        <dl>
          <div>
            <dt>R0Browser CLI</dt>
            <dd>
              {!status
                ? "—"
                : !status.cli_installed
                  ? t("未在 PATH 中找到")
                  : (status.cli_version || "CLI") +
                    (install ? " · " + t("需要升级") : "")}
            </dd>
          </div>
          <div>
            <dt>{t("管理器授权来源")}</dt>
            <dd>
              {!status
                ? "—"
                : status.auth === "api_key"
                  ? "R0_API_KEY"
                  : status.auth === "manager"
                    ? t("当前登录账号")
                    : t("密钥不匹配")}
            </dd>
          </div>
          <div>
            <dt>{t("浏览器内核")}</dt>
            <dd>{!status ? "—" : status.kernel_version || t("未安装")}</dd>
          </div>
        </dl>
        <p>
          {t(
            "这里只检测管理器所在的电脑。请在 Agent 实际运行的终端执行只读自检。",
          )}
        </p>
        <footer>
          <code>r0browser agent --json</code>
          <button
            className="secondary"
            onClick={() => copy("r0browser agent --json")}
          >
            {t("复制自检命令")}
          </button>
          {install && (
            <a
              className="primary"
              href="https://www.r0browser.com/docs/cli"
              target="_blank"
              rel="noreferrer"
            >
              {t("安装或更新 CLI")} <ArrowUpRight size={14} />
            </a>
          )}
          <button
            className={configure ? "primary" : "secondary"}
            aria-expanded={setup}
            onClick={() => setSetup(!setup)}
          >
            {t("配置本机")}
          </button>
        </footer>
        {setup && (
          <p className="agent-guide">
            {t(
              "在运行 CLI 的用户环境变量中添加 R0_API_KEY，值为上方复制的 Key。重新打开终端和 Agent，运行 r0browser auth status --json。首次使用请运行 r0browser init --json 准备内核。不要将 Key 粘贴到聊天中。",
            )}
          </p>
        )}
      </article>
      <article className="agent-panel">
        <header>
          <h2>{t("交给 Agent")}</h2>
        </header>
        <p className="agent-prompt">{prompt}</p>
        <footer>
          <button
            className={install || configure ? "secondary" : "primary"}
            onClick={() => copy(prompt)}
          >
            <Clipboard size={15} />
            {t("复制 Agent 指令")}
          </button>
          <button className="secondary" onClick={exportSkill}>
            <Download size={15} />
            {t("导出 SKILL.md")}
          </button>
        </footer>
      </article>
      <article className="agent-panel">
        <header>
          <h2>
            {t("浏览器任务")} · {tasks.length}
          </h2>
        </header>
        {error && <p role="alert">{error}</p>}
        {!error && !tasks.length && (
          <p>{t("暂无任务。Agent 连接浏览器后，可在这里暂停或接管。")}</p>
        )}
        {tasks.length > 0 && (
          <p>
            {t(
              "暂停或接管会阻止后续操作。结束任务会断开 Agent，保留浏览器窗口。",
            )}
          </p>
        )}
        {tasks.map((task) => (
          <div className="agent-task" key={task.task_id}>
            <header>
              <strong>
                {t(labels[task.state])} · {task.last_action}
              </strong>
              <time>
                {new Date(task.updated_at * 1000).toLocaleTimeString()}
              </time>
            </header>
            <p>
              {t("环境")} {task.profile_id} · {t("任务")} {task.task_id}
            </p>
            <footer>
              {(Object.keys(actions) as Control[])
                .filter(
                  (a) =>
                    a === "end" ||
                    (a === "pause" && task.state === "active") ||
                    (a === "continue" && task.state === "paused") ||
                    (a === "takeover" && task.state !== "manual") ||
                    (a === "handoff" && task.state !== "handoff"),
                )
                .map((a) => (
                  <button
                    className="secondary"
                    disabled={busy}
                    key={a}
                    onClick={() => change(task, a)}
                  >
                    {t(actions[a])}
                  </button>
                ))}
              {task.state === "handoff" && (
                <button
                  className="primary"
                  onClick={() =>
                    copy(
                      t(
                        "在同一终端执行以下命令，先读取页面快照并向我确认下一步。",
                      ) +
                        "\nr0browser task resume " +
                        task.task_id +
                        " --json",
                    )
                  }
                >
                  {t("复制移交指令")}
                </button>
              )}
            </footer>
          </div>
        ))}
      </article>
    </section>
  );
}
