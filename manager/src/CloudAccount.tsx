import { useInternational } from "./region";
import { t as tr, useLanguage, dateLocale, LanguageSwitcher, initializeLanguage } from "./i18n";
import Expansions from "./Expansions";
import {
  RegistrationTrialStatus,
  type RegistrationTrialEntitlement,
} from "./RegistrationTrialNotice";
import React, { useEffect, useState } from "react";
type CloudState = {
  signed_in: boolean;
  required: boolean;
  error?: string;
  user?: {
    email: string;
    name: string;
    entitlement: RegistrationTrialEntitlement & {
      plan_name: string;
      device_limit: number;
    };
  };
};
async function cloud(path: string, body?: unknown) {
  const response = await fetch(
    "/api/cloud/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "请求失败");
  return data;
}
export default function CloudAccount({ onSessionChange }: { onSessionChange: () => void }) {
  useLanguage();
  const international = useInternational();
  const [state, setState] = useState<CloudState | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [releases, setReleases] = useState<
      | {
          id: string;
          kind: string;
          version: string;
          url: string;
          notes: string;
          channel: string;
          platform: string;
        }[]
      | null
    >(null);
  const refresh = () =>
    cloud("info")
      .then(setState)
      .catch((e) => setError(e.message));
  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 30000);
    return () => clearInterval(timer);
  }, []);
  async function login(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true);
    setError("");
    try {
      setState(await cloud("login", data));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="cloud-account">
      {!international && state?.user && !state.user.entitlement.registration_trial && <Expansions />}
      <section className="cloud-card">
        <h2>{tr("个人中心")}</h2>
        <p>{tr("登录后自动登记当前设备，启动环境时检查套餐授权。")}</p>
        {(error || state?.error) && (
          <p role="alert" className="cloud-error">
            {tr(error || state?.error)}
          </p>
        )}
        {!state ? (
          <p>{tr("正在读取账号…")}</p>
        ) : state.user ? (
          <>
            <h3>{state.user.name}</h3>
            <p>{state.user.email}</p>
            <RegistrationTrialStatus entitlement={state.user.entitlement} />
            <dl>
              <dt>{tr("当前套餐")}</dt>
              <dd>{tr(state.user.entitlement.plan_name)}</dd>
              <dt>{tr("授权状态")}</dt>
              <dd>{state.user.entitlement.active ? tr("生效中") : tr("已到期或撤销")}</dd>
              <dt>{tr("到期时间")}</dt>
              <dd>
                {state.user.entitlement.expires_at
                  ? new Date(state.user.entitlement.expires_at).toLocaleString(dateLocale())
                  : tr("未开通套餐")}
              </dd>
              <dt>{tr("设备额度")}</dt>
              <dd>{tr("不限设备数")}</dd>
            </dl>
          </>
        ) : (
          <form onSubmit={login}>
            <label>
              {tr("邮箱")}
              <input name="email" type="email" required autoComplete="email" />
            </label>
            <label>
              {tr("密码")}
              <input name="password" type="password" required autoComplete="current-password" />
            </label>
            <button className="primary" disabled={busy}>
              {busy ? tr("正在登录…") : tr("登录并登记设备")}
            </button>
          </form>
        )}
        {state && !state.required && <p>{tr("开发模式：当前不强制检查启动授权。")}</p>}
      </section>
      <section className="cloud-card">
        <h2>{tr("版本更新")}</h2>
        <p>{tr("客户端与浏览器内核分别发布。下载后手动安装更新。")}</p>
        <button
          className="secondary"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setError("");
            try {
              setReleases(await cloud("releases"));
            } catch (e) {
              setError((e as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          {tr("检查发布版本")}
        </button>
        {releases !== null &&
          (releases.length === 0 ? (
            <p>{tr("暂无已发布版本。")}</p>
          ) : (
            releases
              .filter((r) => r.platform === "windows-x64")
              .slice(0, 10)
              .map((r) => (
                <article key={r.id}>
                  <h3>
                    {r.kind === "client" ? tr("客户端") : tr("内核")} {r.version} · {r.channel}
                  </h3>
                  <p>{r.notes}</p>
                  <a href={r.url} target="_blank" rel="noreferrer">
                    {tr("下载此版本 ↗")}
                  </a>
                </article>
              ))
          ))}
      </section>
    </div>
  );
}
