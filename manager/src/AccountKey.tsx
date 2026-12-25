import { useEffect, useRef, useState } from "react";
import {
  CalendarDays,
  Check,
  Copy,
  Eye,
  EyeOff,
  KeyRound,
  RefreshCw,
} from "lucide-react";
import { dateLocale, t } from "./i18n";
import "./account-key.css";

type AccountKeyInfo = {
  user_id: string;
  mcp_override: boolean;
  entitlement: {
    active: boolean;
    launch_enabled: boolean;
    revoked: boolean;
    registration_trial?: boolean;
    plan_name: string;
    expires_at: string | null;
  };
  item: {
    id: string;
    status: string;
    can_reveal: boolean;
    key_prefix: string;
    key_last4: string;
    expires_at: string | null;
  } | null;
};

async function request<T>(id?: string): Promise<T> {
  const response = await fetch("/api/cloud/api-key" + (id ? "/reveal" : ""), {
    cache: "no-store",
    ...(id
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-R0-Client": "manager",
          },
          body: JSON.stringify({ id }),
        }
      : {}),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || t("暂时无法读取 API Key"));
  return data;
}

function eligible(info: AccountKeyInfo, now: number) {
  const { entitlement: plan, item } = info;
  return (
    plan.active &&
    plan.launch_enabled &&
    !plan.revoked &&
    Date.parse(plan.expires_at || "") > now &&
    item?.status === "ACTIVE" &&
    (!item.expires_at || Date.parse(item.expires_at) > now)
  );
}

export default function AccountKey({
  userId,
  welcome,
  agent,
  onBilling,
}: {
  userId: string;
  welcome: boolean;
  agent: boolean;
  onBilling: () => void;
}) {
  const [info, setInfo] = useState<AccountKeyInfo>();
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [now, setNow] = useState(Date.now);
  const sequence = useRef(0);
  const current = (op: number) => op === sequence.current && !document.hidden;

  async function reveal(info: AccountKeyInfo, copy: boolean) {
    const key = info.item;
    if (!key?.can_reveal || !eligible(info, Date.now())) return;
    const op = ++sequence.current;
    setBusy(true);
    setError("");
    setCopied(false);
    try {
      const value = secret
        ? { id: key.id, api_key: secret }
        : await request<{ id: string; api_key: string }>(key.id);
      if (!current(op) || !eligible(info, Date.now())) return;
      if (key.id !== value.id || !value.api_key)
        throw new Error(t("API Key 已更新，请刷新后重试"));
      if (!copy) {
        setSecret(value.api_key);
        return;
      }
      try {
        await navigator.clipboard.writeText(value.api_key);
        if (current(op)) setCopied(true);
      } catch {
        if (current(op)) {
          setSecret(value.api_key);
          setError(t("无法复制到剪贴板，请手动复制。"));
        }
      }
    } catch (e) {
      if (current(op)) setError((e as Error).message);
    } finally {
      if (current(op)) setBusy(false);
    }
  }

  async function load(first = false) {
    const op = ++sequence.current;
    setBusy(true);
    setError("");
    setSecret("");
    setCopied(false);
    try {
      const result = await request<AccountKeyInfo>();
      if (!current(op)) return;
      if (result.user_id !== userId)
        throw new Error(t("账号已切换，请刷新页面。"));
      setInfo(result);
      setNow(Date.now());
      if (
        first &&
        result.entitlement.registration_trial &&
        eligible(result, Date.now())
      ) {
        await reveal(result, false);
      }
    } catch (e) {
      if (current(op)) {
        setInfo(undefined);
        setError((e as Error).message);
      }
    } finally {
      if (current(op)) setBusy(false);
    }
  }

  useEffect(() => {
    function clear() {
      sequence.current++;
      setSecret("");
      setCopied(false);
      setBusy(false);
    }
    function visibility() {
      if (document.hidden) clear();
      else void load();
    }
    void load(welcome);
    const clock = window.setInterval(() => setNow(Date.now()), 1000);
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("pagehide", clear);
    return () => {
      sequence.current++;
      window.clearInterval(clock);
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", clear);
    };
  }, [userId]);

  useEffect(() => {
    if (!secret) return;
    const timer = setTimeout(() => setSecret(""), 30_000);
    return () => clearTimeout(timer);
  }, [secret]);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2500);
    return () => clearTimeout(timer);
  }, [copied]);

  const plan = info?.entitlement;
  const item = info?.item;
  const usable = info && eligible(info, now);
  const active =
    plan?.active &&
    !plan.revoked &&
    plan.launch_enabled &&
    Date.parse(plan.expires_at || "") > now;
  const trial = welcome && plan?.registration_trial && active;
  const allowed = usable && item?.can_reveal;
  const show = allowed && secret;
  return (
    <section
      className={"account-key" + (agent ? " account-key-agent" : "")}
      aria-label="R0_API_KEY"
    >
      <div className="account-key-title">
        <KeyRound size={20} />
        <h2>{t(trial ? "注册成功，体验套餐已生效" : "默认 API Key")}</h2>
        {info && (
          <span className={usable ? "key-active" : ""}>
            {t(usable ? "可用" : !active ? "套餐未生效或已到期" : "不可用")}
          </span>
        )}
        <button
          type="button"
          className="icon-button"
          aria-label={t("刷新 API Key")}
          disabled={busy}
          onClick={() => void load()}
        >
          <RefreshCw size={16} />
        </button>
      </div>
      {info && plan ? (
        <div className="account-key-body">
          <div>
            <strong>R0_API_KEY</strong>
            <code data-private="true">
              {show ||
                (item
                  ? item.key_prefix + "…" + item.key_last4
                  : t("尚未生成默认 API Key"))}
            </code>
            <div className="account-key-actions">
              <button
                type="button"
                className="primary"
                disabled={busy || !allowed}
                onClick={() => void reveal(info, true)}
              >
                {copied ? <Check size={16} /> : <Copy size={16} />}
                {t(copied ? "已复制" : "复制 API Key")}
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy || !allowed}
                onClick={() =>
                  show ? setSecret("") : void reveal(info, false)
                }
              >
                {show ? <EyeOff size={16} /> : <Eye size={16} />}
                {t(show ? "隐藏" : "查看完整 Key")}
              </button>
            </div>
            {show && (
              <small>{t("30 秒后自动隐藏，请勿分享密钥或截图。")}</small>
            )}
            {active && !allowed && (
              <small>{t("请前往官网个人中心检查或重置默认 API Key。")}</small>
            )}
          </div>
          <div className="account-key-plan">
            <span>
              <CalendarDays size={16} />
              {t("套餐有效期至")}
            </span>
            <strong>
              {plan.expires_at
                ? new Date(plan.expires_at).toLocaleString(dateLocale())
                : t("未开通套餐")}
            </strong>
            {plan.plan_name && <span>{t(plan.plan_name)}</span>}
            {!active && (
              <button className="secondary" onClick={onBilling}>
                {t("开通或续费套餐")}
              </button>
            )}
          </div>
        </div>
      ) : (
        busy && <p>{t("正在读取 API Key…")}</p>
      )}
      {error && <p role="alert">{error}</p>}
      {agent && (
        <p>
          {t(
            info?.mcp_override
              ? "上方为账号默认 Key，请确保管理器和 Agent 使用同一个 R0_API_KEY。"
              : "在运行 Agent 的终端配置 R0_API_KEY，无需输入邮箱和密码。",
          )}
        </p>
      )}
    </section>
  );
}
