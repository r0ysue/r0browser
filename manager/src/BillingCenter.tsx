import React, { useEffect, useState } from "react";
import { Layers, CalendarDays, Plus, RefreshCw } from "lucide-react";
import { t, useLanguage, dateLocale } from "./i18n";
import Expansions from "./Expansions";
import { RegistrationTrialStatus } from "./RegistrationTrialNotice";
import SubscriptionCheckout from "./SubscriptionCheckout";
type Row = Record<string, any>;
async function get(path: string) {
  const response = await fetch("/api/cloud/" + path);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "请求失败");
  return data;
}
export default function BillingCenter() {
  useLanguage();
  const [user, setUser] = useState<Row | null>(null),
    [plans, setPlans] = useState<Row[]>([]),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(true),
    [selected, setSelected] = useState<Row | null>(null);
  async function load() {
    setLoading(true);
    setError("");
    try {
      const [info, items] = await Promise.all([get("info"), get("plans")]);
      if (!info.user) throw new Error(info.error || t("请先登录"));
      setUser(info.user);
      setPlans(items);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    load();
    const timer = setInterval(load, 30000);
    return () => clearInterval(timer);
  }, []);
  const e = user?.entitlement;
  const format = (value: string) =>
    value ? new Date(value).toLocaleString(dateLocale()) : t("未开通套餐");
  return (
    <div className="billing-center">
      <section className="panel billing-overview">
        <div className="panel-heading">
          <div>
            <h2>{t("费用中心")}</h2>
            <p>{user?.email || t("正在读取账号…")}</p>
          </div>
          <button className="secondary" disabled={loading} onClick={load}>
            <RefreshCw size={15} />
            {t("刷新")}
          </button>
        </div>
        {error && (
          <p role="alert" className="cloud-error">
            {t(error)}
          </p>
        )}
        {e && (
          <>
            <RegistrationTrialStatus entitlement={e} />
            <div className="billing-stats">
              <article>
                <Layers size={21} />
                <span>{t("当前套餐")}</span>
                <strong>{t(e.plan_name)}</strong>
                <small>{t(e.active ? "生效中" : e.plan_id ? "已到期或撤销" : "未开通套餐")}</small>
              </article>
              <article>
                <CalendarDays size={21} />
                <span>{t("到期时间")}</span>
                <strong className="billing-date">{format(e.expires_at)}</strong>
                <small>{t("不限设备数")}</small>
              </article>
              <article>
                <Plus size={21} />
                <span>{t("可用实例总数")}</span>
                <strong>{e.total_instances}</strong>
                <small>
                  {t("基础 {0} + 扩容 {1}", e.base_instances, e.extra_instances)} ·{" "}
                  {t("已使用 {0} 个实例", e.used_instances)}
                </small>
              </article>
            </div>
            {e.next_expiry && (
              <p className="billing-hint">
                {t("下次扩容到期")}：{format(e.next_expiry)}
              </p>
            )}
            {e.registration_trial ? (
              <p className="billing-hint">{t("开通正式套餐后可购买实例扩容。")}</p>
            ) : (
              !e.active && (
                <p className="billing-hint">
                  {t("开通有效套餐后即可使用实例，扩容需要基础套餐覆盖相应天数。")}
                </p>
              )
            )}
          </>
        )}
      </section>
      <section className="panel billing-plans">
        <h2>{t("可购买套餐")}</h2>
        <p>{t("支持支付宝和微信支付，付款后自动开通，所有设备共享实例额度。")}</p>
        <div className="billing-plan-grid">
          {plans.map((plan) => (
            <article key={plan.id}>
              <span className="billing-plan-icon">
                <Layers size={23} />
              </span>
              <h3>{t(plan.name)}</h3>
              <div className="billing-price">
                ¥{(plan.price_fen / 100).toFixed(2)}
                <small>
                  {" "}
                  / {plan.days} {t("天")}
                </small>
              </div>
              <ul>
                <li>{t("包含 {0} 个实例", plan.instance_limit)}</li>
                <li>{t("不限设备数")}</li>
                <li>{t("支持按需购买实例扩容包")}</li>
              </ul>
              <button className="primary" onClick={() => setSelected(plan)}>
                {t(e?.registration_trial ? "开通正式套餐" : "开通 / 续费")}
              </button>
            </article>
          ))}
        </div>
        {!loading && !plans.length && !error && <p>{t("暂无可购买套餐")}</p>}
      </section>
      {user && !e?.registration_trial && <Expansions onPaid={load} />}
      {user && (
        <SubscriptionCheckout plan={selected} onClose={() => setSelected(null)} onPaid={load} />
      )}
    </div>
  );
}
