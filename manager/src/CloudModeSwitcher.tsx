import { TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { t, useLanguage } from "./i18n";

const RELEASE_BUILD = import.meta.env.VITE_R0_RELEASE_BUILD === "true";

export default function CloudModeSwitcher() {
  useLanguage();
  const dialog = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState(""),
    [switchable, setSwitchable] = useState(false),
    [allowLocal, setAllowLocal] = useState(false),
    [origin, setOrigin] = useState(""),
    [pending, setPending] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    fetch("/api/cloud/mode")
      .then(async (r) => {
        const d = await r.json();
        if (!r.ok) throw new Error(d.error);
        if (active) {
          setMode(d.mode);
          setSwitchable(d.switchable === true);
          setAllowLocal(d.allow_local === true);
          setOrigin(d.origin);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    if (pending) dialog.current?.showModal();
  }, [pending]);

  function choose(next: string) {
    if (busy || next === mode) return;
    if (mode === "local" || next === "local") return void change(next);
    setError("");
    setPending(next);
  }

  function cancel() {
    if (busy) return;
    dialog.current?.close();
    setPending("");
    setError("");
  }

  async function change(next: string) {
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/cloud/mode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: next }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error);
      window.location.reload();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  if (!switchable) return null;
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", gap: 4, maxWidth: 280 }}>
      <select
        className="language-switcher"
        aria-label={t("服务模式")}
        title={origin}
        value={mode}
        disabled={busy || !mode}
        onChange={(e) => choose(e.target.value)}
      >
        <option value="global">International</option>
        <option value="cn">{t("中国大陆")}</option>
        {!RELEASE_BUILD && allowLocal && <option value="local">{t("本地模式")}</option>}
      </select>
      {pending &&
        createPortal(
          <dialog
            ref={dialog}
            className="confirm region-switch-dialog"
            aria-labelledby="region-switch-title"
            aria-describedby="region-switch-details"
            onCancel={(e) => {
              e.preventDefault();
              cancel();
            }}
          >
            <h2 id="region-switch-title">
              <TriangleAlert size={23} aria-hidden="true" />
              {t(pending === "cn" ? "切换到国内线路？" : "切换到国际线路？")}
            </h2>
            <p id="region-switch-details">
              <strong>{t("国际线路和国内线路的账号与数据互不相通。")}</strong>
              {t(
                "订阅和 API Key 不能跨线路使用。原有浏览器环境会保留，切回原线路即可查看。",
              )}
            </p>
            {error && <p role="alert">{t(error)}</p>}
            <div>
              <button type="button" className="secondary" disabled={busy} onClick={cancel}>
                {t("取消")}
              </button>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => void change(pending)}
              >
                {t(busy ? "正在切换…" : "确认切换")}
              </button>
            </div>
          </dialog>,
          document.body,
        )}
      {error && !pending && (
        <small role="alert" style={{ color: "#b42318" }}>
          {t(error)}
        </small>
      )}
    </span>
  );
}
