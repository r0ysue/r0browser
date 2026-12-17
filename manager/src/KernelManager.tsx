import React, { useEffect, useMemo, useRef, useState } from "react";
import { CheckCircle2, Download, HardDrive, RefreshCw } from "lucide-react";
import { t as tr, useLanguage } from "./i18n";

type Release = {
  id: string;
  version: string;
  channel: string;
  filename: string;
  size_bytes: number;
  sha256: string;
  recommended: boolean;
  installed: boolean;
  managed: boolean;
  update_available: boolean;
  current: boolean;
};
type Installed = {
  version: string;
  channel: string;
  available: boolean;
  current: boolean;
  external: boolean;
  executable: string;
};
type KernelState = {
  current_version: string;
  root: string;
  diagnostic_log: string;
  installed: Installed[];
  releases: Release[];
  release_error: string;
  auto_download_job?: Job | null;
  auto_download_error?: string;
};
type Job = {
  id: string;
  asset_id?: string;
  version: string;
  filename: string;
  status: string;
  downloaded: number;
  total: number;
  progress: number;
  created_at?: number;
  error: string;
  stage?: string;
  diagnostic_log?: string;
};

async function kernelApi(path: string, body?: unknown) {
  const response = await fetch(
    `/api/kernels${path}`,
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
const fileSize = (value: number) => `${(value / 1024 / 1024).toFixed(1)} MB`;

const isFinished = (job?: Job | null) => job?.status === "completed" || job?.status === "failed";
const jobStatusLabel: Record<string, string> = {
  queued: "正在等待内核下载",
  downloading: "正在下载内核",
  verifying: "正在校验内核安装包",
  extracting: "正在解压内核安装包",
  installing: "正在安装内核",
};

export default function KernelManager({
  onChanged,
  focusProgress = false,
  launchJobIds,
  onProgressFocused,
}: {
  onChanged: () => void;
  focusProgress?: boolean;
  launchJobIds: string[];
  onProgressFocused?: () => void;
}) {
  useLanguage();
  const [state, setState] = useState<KernelState | null>(null);
  const [channel, setChannel] = useState("stable");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [launchJobs, setLaunchJobs] = useState<Record<string, Job>>({});
  const [pollError, setPollError] = useState("");
  const managerRef = useRef<HTMLDivElement>(null);
  const progressRef = useRef<HTMLDivElement>(null);
  const jobIds = [...new Set([...launchJobIds, ...(job ? [job.id] : [])])];
  const knownJobs = jobIds
    .map((id) => launchJobs[id] || (job?.id === id ? job : null))
    .filter((item): item is Job => Boolean(item));
  const pendingJobs = jobIds.filter((id) => !isFinished(knownJobs.find((item) => item.id === id)));
  const pendingKey = pendingJobs.join(",");
  // A new install attempt replaces the previous failure for that version.
  const latestAttempts = new Map<string, Job>();
  for (const item of knownJobs) {
    const previous = latestAttempts.get(item.version);
    if (!previous || (item.created_at ?? 0) > (previous.created_at ?? 0)) {
      latestAttempts.set(item.version, item);
    }
  }
  const visibleJobs = knownJobs.filter((item) =>
    item.status !== "completed" &&
    (item.status !== "failed" || latestAttempts.get(item.version)?.id === item.id),
  );
  const focusJob = visibleJobs.find(
    (item) => item.status !== "failed" || launchJobIds.includes(item.id),
  );
  const loaded = launchJobIds.length
    ? knownJobs.some((item) => launchJobIds.includes(item.id)) || Boolean(pollError)
    : state !== null || Boolean(error);
  useEffect(() => {
    if (!focusProgress || !loaded) return;
    // Wait for the job to load so navigation lands on its progress, not the settings header.
    const target = progressRef.current || managerRef.current;
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "center" });
    onProgressFocused?.();
  }, [focusProgress, loaded, onProgressFocused]);
  const refresh = async (force = false) => {
    setBusy(true);
    setError("");
    try {
      const next = (await (force ? kernelApi("/check", {}) : kernelApi(""))) as KernelState;
      setState(next);
      const latestJob = next.auto_download_job;
      const recovered =
        latestJob?.status === "failed" &&
        next.installed.some((item) => item.version === latestJob.version && item.available) &&
        !next.releases.some((release) => release.id === latestJob.asset_id && release.update_available);
      setJob(recovered ? null : latestJob || null);
      if (recovered) {
        setMessage(tr("已检测到完整可用内核，无需重新下载。上次下载失败记录保留在诊断日志中。"));
      } else if (next.auto_download_error && next.auto_download_error !== latestJob?.error) {
        setError(next.auto_download_error);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    void refresh();
  }, []);
  useEffect(() => {
    if (!pendingKey) {
      setPollError("");
      return;
    }
    const pendingIds = pendingKey.split(",");
    let active = true;
    let timer: number | undefined;
    const poll = async () => {
      const responses = await Promise.allSettled(
        pendingIds.map(async (id) => (await kernelApi("/jobs/" + encodeURIComponent(id))) as Job),
      );
      if (!active) return;

      const updated = responses.flatMap((entry) =>
        entry.status === "fulfilled" ? [entry.value] : [],
      );
      const firstError = responses.find((entry) => entry.status === "rejected");
      const reason = firstError?.reason;
      setPollError(reason instanceof Error ? reason.message : String(reason ?? ""));
      if (updated.length) {
        setLaunchJobs((current) => ({
          ...current,
          ...Object.fromEntries(updated.map((item) => [item.id, item])),
        }));
        setJob((current) => updated.find((item) => item.id === current?.id) || current);
      }

      if (updated.some((item) => item.status === "completed")) {
        setMessage(tr("内核下载、校验并安装完成。"));
        void refresh(true);
      }
      if (updated.some(isFinished)) onChanged();
      if (updated.length !== pendingIds.length || updated.some((item) => !isFinished(item))) {
        timer = window.setTimeout(poll, 750);
      }
    };
    void poll();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [pendingKey]);
  const releases = useMemo(
    () => state?.releases.filter((item) => item.channel === channel) || [],
    [state, channel],
  );
  async function download(release: Release) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      setJob(await kernelApi("/download", { asset_id: release.id }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function activate(version: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await kernelApi(`/${version}/activate`, {});
      setMessage(tr("默认内核已切换。"));
      await refresh();
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove(version: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await kernelApi(`/${version}/delete`, {});
      setMessage(tr("内核版本已删除。"));
      await refresh();
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div
      className="kernel-manager"
      ref={managerRef}
      tabIndex={-1}
      role="region"
      aria-labelledby="kernel-manager-title"
    >
      <div className="kernel-heading">
        <div>
          <h3 id="kernel-manager-title">{tr("浏览器内核管理")}</h3>
          <p>{tr("从官网下载安装内核；不同版本并存，已有环境继续使用其绑定版本。")}</p>
        </div>
        <button className="secondary" disabled={busy} onClick={() => void refresh(true)}>
          <RefreshCw size={14} />
          {tr("检查更新")}
        </button>
      </div>
      {(error || pollError) && (
        <p className="cloud-error" role="alert">
          {tr(error || pollError)}
        </p>
      )}
      {state?.diagnostic_log && !visibleJobs.some((item) => item.status === "failed") && (
        <p className="muted">
          {tr("诊断日志")}：<code>{state.diagnostic_log}</code>
        </p>
      )}
      {message && (
        <p className="kernel-message" role="status">
          <CheckCircle2 size={15} />
          {tr(message)}
        </p>
      )}
      <div className="kernel-summary">
        <HardDrive size={18} />
        <div>
          <span>{tr("当前默认内核")}</span>
          <strong>{state?.current_version || tr("正在读取…")}</strong>
          <small>{state?.root}</small>
        </div>
      </div>
      <label className="kernel-channel">
        {tr("更新渠道")}{" "}
        <select value={channel} onChange={(event) => setChannel(event.target.value)}>
          <option value="stable">{tr("正式版")}</option>
          <option value="beta">{tr("测试版")}</option>
        </select>
      </label>
      {visibleJobs.map((item) => (
        <div
          key={item.id}
          className="kernel-progress"
          ref={focusJob?.id === item.id ? progressRef : undefined}
          tabIndex={-1}
          role="region"
          aria-label={item.status === "failed"
            ? tr("Chrome {0} 安装失败", item.version)
            : tr("内核下载进度")}
        >
          {item.status === "failed" ? (
            <>
              <strong>{tr("Chrome {0} 安装失败", item.version)}</strong>
              <p className="cloud-error" role="alert">{tr(item.error || "请求失败")}</p>
              {(item.diagnostic_log || state?.diagnostic_log || item.stage) && (
                <p className="muted">
                  {(item.diagnostic_log || state?.diagnostic_log) && (
                    <>{tr("诊断日志")}：<code>{item.diagnostic_log || state?.diagnostic_log}</code></>
                  )}
                  {item.stage && (
                    <> · {tr("失败阶段")}：{tr(jobStatusLabel[item.stage] || item.stage)}</>
                  )}
                </p>
              )}
              {!state?.releases.some((release) => release.id === item.asset_id && release.update_available) && (
                <p className="muted">
                  {tr("自动重试已暂停。处理失败原因后，请点击“下载并安装”手动重试；已校验的缓存会复用。")}
                </p>
              )}
            </>
          ) : (
            <>
              <div>
                <span>{tr(jobStatusLabel[item.status] || "正在处理")} · Chrome {item.version}</span>
                <b>{item.progress}%</b>
              </div>
              <progress
                max={100}
                value={item.progress}
                aria-label={tr("内核下载进度") + " " + item.version}
              />
              <small>{fileSize(item.downloaded)} / {fileSize(item.total)}</small>
            </>
          )}
        </div>
      ))}
      <div className="kernel-release-list">
        {releases.map((release) => (
          <article key={release.id}>
            <div>
              <strong>{release.version}</strong>
              <span>{release.recommended ? tr("官网推荐") : tr("历史版本")}</span>
              <small>
                {release.filename} · {fileSize(release.size_bytes)}
              </small>
            </div>
            <div className="kernel-actions">
              {release.current && (
                <span className="status running">
                  <i />
                  {tr("当前")}
                </span>
              )}
              {(!release.installed || !release.managed || release.update_available) && (
                <button
                  className="secondary"
                  disabled={busy || Boolean(pendingJobs.length)}
                  onClick={() => void download(release)}
                >
                  <Download size={14} />
                  {release.update_available
                    ? tr("更新此版本")
                    : release.installed
                      ? tr("下载到管理器")
                      : tr("下载并安装")}
                </button>
              )}
              {release.installed && !release.current && (
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => void activate(release.version)}
                >
                  {tr("设为默认")}
                </button>
              )}
            </div>
          </article>
        ))}
        {state && !state.release_error && releases.length === 0 && (
          <p className="muted">{tr("当前渠道暂无可用内核版本。")}</p>
        )}
        {state?.release_error && <p className="cloud-error">{tr(state.release_error)}</p>}
      </div>
      <h4 className="kernel-installed-title">{tr("已安装版本")}</h4>
      <div className="kernel-release-list">
        {state?.installed.map((item) => (
          <article key={item.version}>
            <div>
              <strong>{item.version}</strong>
              <span>
                {!item.available
                  ? tr("文件缺失或损坏，请重新安装")
                  : item.external
                    ? tr("外部内核")
                    : tr("管理器安装")}
              </span>
              <small>{item.executable}</small>
            </div>
            <div className="kernel-actions">
              {item.current ? (
                <span className="status running">
                  <i />
                  {tr("当前")}
                </span>
              ) : (
                <>
                  <button
                    className="primary"
                    disabled={busy || !item.available}
                    onClick={() => void activate(item.version)}
                  >
                    {tr("回滚到此版本")}
                  </button>
                  {!item.external && (
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => void remove(item.version)}
                    >
                      {tr("删除")}
                    </button>
                  )}
                </>
              )}
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
