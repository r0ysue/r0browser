import { useState, type ReactNode } from "react";
import { t as tr, useLanguage } from "./i18n";

export default function ManagerShell({ children }: { children: ReactNode }) {
  useLanguage();
  const [busy, setBusy] = useState(false);
  const [stopped, setStopped] = useState(false);
  const [error, setError] = useState("");
  async function quit() {
    if (
      busy ||
      !window.confirm(tr("退出管理器后台？请先关闭所有浏览器环境，并等待内核下载安装完成。"))
    )
      return;
    setBusy(true);
    setError("");
    try {
      const configResponse = await fetch("/api/manager/control");
      if (!configResponse.ok) throw new Error("无法连接管理器，请确认后台状态");
      const config = await configResponse.json();
      const response = await fetch("/api/manager/shutdown", {
        method: "POST",
        headers: { "Content-Type": "application/json", "r0-api-key": config.token },
        body: "{}",
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "退出失败");
      setStopped(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "退出失败");
    } finally {
      setBusy(false);
    }
  }
  if (stopped)
    return (
      <main style={{ padding: "15vh 10vw" }}>
        <h1>{tr("管理器正在退出")}</h1>
        <p>
          {tr(
            "可以关闭此窗口，再运行安装包。安装器会确认后台已完全停止。环境数据和登录信息会保留。",
          )}
        </p>
      </main>
    );
  return (
    <>
      {children}
      <aside
        style={{
          position: "fixed",
          right: 18,
          bottom: 12,
          zIndex: 1000,
          textAlign: "right",
          maxWidth: 440,
        }}
      >
        {error && (
          <p role="alert" className="cloud-error" style={{ background: "white", padding: 10 }}>
            {tr(error)}
          </p>
        )}
        <button className="secondary" disabled={busy} onClick={quit}>
          {tr(busy ? "正在退出…" : "退出管理器")}
        </button>
      </aside>
    </>
  );
}
