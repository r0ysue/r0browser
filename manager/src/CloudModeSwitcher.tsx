import { useEffect, useState } from "react";
import { t, useLanguage } from "./i18n";

const RELEASE_BUILD = import.meta.env.VITE_R0_RELEASE_BUILD === "true";

export default function CloudModeSwitcher() {
  if (RELEASE_BUILD) return null;
  return <CloudModeSelector />;
}

function CloudModeSelector() {
  useLanguage();
  const [mode, setMode] = useState(""),
    [origin, setOrigin] = useState(""),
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
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", gap: 4, maxWidth: 280 }}>
      <select
        className="language-switcher"
        aria-label={t("服务模式")}
        title={origin}
        value={mode}
        disabled={busy || !mode}
        onChange={(e) => void change(e.target.value)}
      >
        {!mode && <option value="">{t("正在读取…")}</option>}
        <option value="online">{t("上线模式")}</option>
        <option value="local">{t("本地模式")}</option>
      </select>
      {error && (
        <small role="alert" style={{ color: "#b42318" }}>
          {t(error)}
        </small>
      )}
    </span>
  );
}
