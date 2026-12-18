import { useRef, useState } from "react";
import { CheckCircle2, CircleAlert, CircleMinus, Copy, LoaderCircle, Wifi, X } from "lucide-react";
import { dateLocale, t } from "./i18n";

type CheckResult = {
  state: "ok" | "failed" | "warning";
  advice: string;
  previous_failure?: string;
  steps: {
    id: string;
    name: string;
    state: "ok" | "failed" | "warning" | "skipped";
    detail: string;
    ms: number | null;
  }[];
  verify_code: number | null;
  host: string;
  checked_at: string;
  chain: { name: string; issuer: string; expires: string; validity: string }[];
  report: string;
  path: string;
};

function detail(step: CheckResult["steps"][number], code: number | null) {
  if (step.id === "tls" && code === 10) return t("证书已过期");
  if (step.id === "tls" && code === 9) return t("证书尚未生效");
  return t(step.detail);
}

function title(result: CheckResult) {
  if (result.state === "ok") return t("网络连接正常");
  if (result.state === "warning") return t("已连接，部分项目需要检查");
  if (result.verify_code === 10) return t("证书已过期");
  if (result.verify_code === 9) return t("证书尚未生效");
  if (result.verify_code !== null) return t("证书校验失败");
  const failed = result.steps.find((step) => step.state === "failed");
  return failed ? t("{0}失败", t(failed.name)) : t("网络检测未完成，请重试。");
}

export default function NetworkCheck({ disabled }: { disabled: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CheckResult | null>(null);
  const [error, setError] = useState("");
  const [copyStatus, setCopyStatus] = useState("");

  async function run() {
    if (!dialog.current?.open) dialog.current?.showModal();
    if (busy) return;
    setBusy(true);
    setResult(null);
    setError("");
    setCopyStatus("");
    try {
      const response = await fetch("/api/cloud/network-check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
        signal: AbortSignal.timeout(50000),
      });
      const data = await response.json();
      if (!response.ok) setError(data.error || "网络检测未完成，请重试。");
      else setResult(data);
    } catch {
      setError("网络检测未完成，请重试。");
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(result.report);
      setCopyStatus("已复制报告");
    } catch {
      setCopyStatus("无法复制，请展开完整报告手动复制。");
    }
  }

  return (
    <>
      <button type="button" disabled={disabled} onClick={run}>
        <Wifi size={15} /> {t("网络检测")}
      </button>
      <dialog ref={dialog} className="network-dialog" aria-labelledby="network-heading">
        <header>
          <h3 id="network-heading">{t("登录服务网络检测")}</h3>
          <button type="button" aria-label={t("关闭")} onClick={() => dialog.current?.close()}>
            <X size={18} />
          </button>
        </header>
        {busy && (
          <p role="status" className="network-status">
            <LoaderCircle className="spin" size={18} /> {t("正在检测网络连接…")}
          </p>
        )}
        {error && <p role="alert">{t(error)}</p>}
        {result && (
          <>
            <div className={`network-status ${result.state}`} role="status">
              {result.state === "ok" ? <CheckCircle2 size={20} /> : <CircleAlert size={20} />}
              <strong>{title(result)}</strong>
              {result.verify_code !== null && <code>verify_code = {result.verify_code}</code>}
            </div>
            <p>
              {result.host} · {new Date(result.checked_at).toLocaleString(dateLocale())}
            </p>
            {result.advice && <p>{t(result.advice)}</p>}
            <ul className="network-steps">
              {result.steps.map((step) => {
                const Icon =
                  step.state === "ok"
                    ? CheckCircle2
                    : step.state === "skipped"
                      ? CircleMinus
                      : CircleAlert;
                return (
                  <li key={step.id} className={step.state}>
                    <Icon size={15} aria-hidden="true" />
                    <span>{t(step.name)}</span>
                  <span>{detail(step, result.verify_code)}</span>
                    <small>{step.ms === null ? "—" : step.ms + " ms"}</small>
                  </li>
                );
              })}
            </ul>
            {result.previous_failure && (
              <p className="network-history">
                <b>{t("最近一次登录失败（历史记录）")}</b>
                <br />
                {result.previous_failure}
              </p>
            )}
            {result.chain.length > 0 && (
              <details open={result.verify_code !== null}>
                <summary>
                  {t("证书链")} · {result.chain.length}
                </summary>
                <ol>
                  {result.chain.map((cert, index) => (
                    <li key={index} className={cert.validity === "在有效期内" ? "" : "bad"}>
                      <div>
                        <b>{cert.name}</b>
                        <small>
                          {t("颁发者")} · {cert.issuer}
                        </small>
                      </div>
                      <div>
                        <strong>{t(cert.validity)}</strong>
                        <small>
                          {t("到期时间")} ·{" "}
                          {new Date(cert.expires).toLocaleDateString(dateLocale())}
                        </small>
                      </div>
                    </li>
                  ))}
                </ol>
              </details>
            )}
            <details>
              <summary>{t("查看完整报告")}</summary>
              <pre>{result.report}</pre>
            </details>
            <p className="network-path">
              {result.path
                ? t("报告已保存在本机 {0}", result.path)
                : t("报告未写入本机，请复制报告。")}
            </p>
            {copyStatus && <p role="status">{t(copyStatus)}</p>}
          </>
        )}
        {!busy && (
          <div className="network-actions">
            <button type="button" className="secondary" onClick={run}>
              {t("重新检测")}
            </button>
            {result && (
              <button type="button" className="primary" onClick={copy}>
                <Copy size={15} /> {t("复制报告")}
              </button>
            )}
          </div>
        )}
      </dialog>
    </>
  );
}
