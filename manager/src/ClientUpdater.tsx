import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Download, PackageOpen, RefreshCw } from "lucide-react";
import { t as tr, useLanguage } from "./i18n";
import "./client-updater.css";

type Release = {
  id: string;
  version: string;
  filename: string;
  size_bytes: number;
  notes: string;
  sha256: string;
};
type Job = {
  id: string;
  asset_id: string;
  version: string;
  status: string;
  progress: number;
  downloaded: number;
  total: number;
  error: string;
};
type UpdateState = {
  current_version: string;
  checked: boolean;
  release: Release | null;
  job: Job | null;
  error: string;
  can_install: boolean;
  install_note: string;
  diagnostic_log: string;
};
const active = (job: Job | null | undefined) =>
  Boolean(job && ["queued", "downloading", "verifying"].includes(job.status));
const fileSize = (value: number) => (value / 1024 / 1024).toFixed(1) + " MB";

async function updateApi(path = "", body?: unknown, token?: string): Promise<UpdateState> {
  const response = await fetch(
    "/api/client-update" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(token ? { "r0-api-key": token } : {}),
          },
          body: JSON.stringify(body),
        },
  );
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || tr("请求失败"));
  return data;
}

// Check once per app mount. Never download or install without a user's click.
export function ClientUpdateNotice({ onOpen }: { onOpen: () => void }) {
  useLanguage();
  const [version, setVersion] = useState("");
  useEffect(() => {
    let mounted = true;
    updateApi("/check")
      .then((value) => {
        if (mounted) setVersion(value.release?.version || "");
      })
      .catch(() => {});
    return () => {
      mounted = false;
    };
  }, []);
  return version ? (
    <button className="secondary" onClick={onOpen}>
      <Download size={14} />
      {tr("发现新版本")} {version}
    </button>
  ) : null;
}

export default function ClientUpdater({
  currentVersion,
  focusRequested = false,
  onFocused,
}: {
  currentVersion: string;
  focusRequested?: boolean;
  onFocused?: () => void;
}) {
  useLanguage();
  const [state, setState] = useState<UpdateState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const submitting = useRef(false);
  const job = state?.job;
  const installing = job?.status === "installing";
  useEffect(() => {
    let mounted = true;
    updateApi()
      .then((value) => {
        if (mounted) setState(value);
      })
      .catch((reason) => {
        if (mounted) setError(reason.message);
      });
    return () => {
      mounted = false;
    };
  }, []);
  useEffect(() => {
    if (!focusRequested || (!state && !error)) return;
    root.current?.focus({ preventScroll: true });
    root.current?.scrollIntoView({ block: "start" });
    onFocused?.();
  }, [focusRequested, Boolean(state), Boolean(error), onFocused]);
  useEffect(() => {
    if (!active(job) && !installing) return;
    let disposed = false,
      pending = false;
    const timer = window.setInterval(async () => {
      if (pending) return;
      pending = true;
      try {
        const next = await updateApi();
        if (disposed) return;
        if (installing && next.job?.status !== "installing") {
          window.location.reload();
          return;
        }
        setState(next);
        setError("");
      } catch (reason) {
        // A disconnected service is expected during the installer handoff.
        if (!disposed && !installing) setError((reason as Error).message);
      } finally {
        pending = false;
      }
    }, 1000);
    return () => {
      disposed = true;
      window.clearInterval(timer);
    };
  }, [job?.id, job?.status]);
  useEffect(() => {
    if (confirm) dialog.current?.showModal();
    else if (dialog.current?.open) dialog.current.close();
  }, [confirm]);

  async function request(path: string, body?: unknown) {
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      setState(await updateApi(path, body));
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  async function install() {
    if (submitting.current || !job || !state?.can_install) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/manager/control");
      if (!response.ok) throw new Error(tr("无法连接管理器，请确认后台状态"));
      const config = await response.json();
      if (!config.token) throw new Error(tr("安装更新需要本机令牌"));
      setState(await updateApi("/install", { job_id: job.id }, config.token));
      setConfirm(false);
    } catch (reason) {
      setError((reason as Error).message);
      setConfirm(false);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  const failure = error || job?.error || state?.error;
  const release = state?.release;
  const ready = job?.status === "ready" && release?.id === job.asset_id;
  return (
    <div
      className="client-updater"
      ref={root}
      tabIndex={-1}
      role="region"
      aria-label={tr("客户端更新")}
    >
      <div className="kernel-heading">
        <div>
          <h3>{tr("客户端更新")}</h3>
          <p>{tr("检查推荐的正式版，下载安装包并校验后，由你确认安装。")}</p>
        </div>
        <button
          className="secondary"
          disabled={busy || active(job) || installing}
          onClick={() => void request("/check")}
        >
          <RefreshCw size={14} className={busy ? "spin" : ""} />
          {tr("检查管理器更新")}
        </button>
      </div>
      <div className="kernel-summary">
        <PackageOpen size={18} />
        <div>
          <span>{tr("当前管理器版本")}</span>
          <strong>{state?.current_version || currentVersion || "—"}</strong>
          <small>
            {tr(
              "环境、Cookie、账号和内核数据独立保存在本机用户数据目录，更新主程序不会覆盖这些数据。",
            )}
          </small>
        </div>
      </div>
      {failure && (
        <p className="cloud-error" role="alert">
          {tr(failure)}
        </p>
      )}
      {state?.checked && !release && !state.error && (
        <p className="client-update-empty">
          <CheckCircle2 size={15} />
          {tr("当前没有更高版本的推荐正式版。")}
        </p>
      )}
      {release && (
        <div className="kernel-release-list">
          <article>
            <div>
              <strong>R0Browser {release.version}</strong>
              <span>
                {tr("官网推荐")} · {tr("正式版")}
              </span>
              <small>
                {release.filename} · {fileSize(release.size_bytes)}
              </small>
              {release.notes && <p>{release.notes}</p>}
              <small className="client-update-hash">SHA-256: {release.sha256}</small>
            </div>
            <div className="kernel-actions">
              {ready ? (
                <button
                  className="primary"
                  disabled={busy || !state.can_install}
                  onClick={() => setConfirm(true)}
                >
                  {tr("安装更新")}
                </button>
              ) : (
                <button
                  className="primary"
                  disabled={busy || active(job) || installing}
                  onClick={() => void request("/download", { asset_id: release.id })}
                >
                  <Download size={14} />
                  {tr(job?.status === "failed" ? "重试下载更新" : "下载更新")}
                </button>
              )}
            </div>
          </article>
        </div>
      )}
      {active(job) && job && (
        <div className="kernel-progress" role="status">
          <div>
            <span>
              {tr(job.status === "verifying" ? "正在校验安装包…" : "正在下载客户端更新…")}{" "}
              {job.version}
            </span>
            <b>{job.progress}%</b>
          </div>
          <progress aria-label={tr("客户端更新下载进度")} max={100} value={job.progress} />
          <small>
            {fileSize(job.downloaded)} / {fileSize(job.total)}
          </small>
        </div>
      )}
      {ready && (
        <p className="client-update-empty">
          <CheckCircle2 size={15} />
          {tr("安装包已通过大小、SHA-256 和版本校验。")}
        </p>
      )}
      {installing && (
        <p role="status">{tr("正在退出并启动安装向导；安装完成或取消后将重新打开管理器。")}</p>
      )}
      {state && !state.can_install && (
        <p className="client-update-note">
          {tr(
            state.install_note ||
              "源码运行模式不支持覆盖安装，请使用已安装的桌面客户端",
          )}
        </p>
      )}
      {state?.diagnostic_log && (
        <p className="client-update-note">
          {tr("诊断日志")}：<code>{state.diagnostic_log}</code>
        </p>
      )}
      <dialog
        className="client-update-dialog"
        ref={dialog}
        aria-labelledby="client-update-confirm-title"
        onCancel={(event) => {
          if (busy) event.preventDefault();
        }}
        onClose={() => setConfirm(false)}
      >
        <h3 id="client-update-confirm-title">{tr("确认安装客户端更新？")}</h3>
        <p>
          {tr(
            "请先关闭所有浏览器环境并等待内核下载完成。管理器将退出并打开安装向导，环境、Cookie 和内核数据会保留。",
          )}
        </p>
        <div>
          <button className="secondary" disabled={busy} onClick={() => setConfirm(false)}>
            {tr("取消")}
          </button>
          <button className="primary" disabled={busy} onClick={() => void install()}>
            {tr(busy ? "正在处理" : "确认更新并退出")}
          </button>
        </div>
      </dialog>
    </div>
  );
}
