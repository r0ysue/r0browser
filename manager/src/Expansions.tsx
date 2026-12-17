import React, { useEffect, useState } from "react";
import { History, Receipt, Layers, ChevronDown } from "lucide-react";
import { t, useLanguage, dateLocale } from "./i18n";
import SubscriptionCheckout, { type ExpansionQuote } from "./SubscriptionCheckout";
import "./expansions.css";
type Data = Record<string, any>;
type Checkout = { quote: ExpansionQuote } | { paymentId: string };
async function request(path = "", body?: unknown) {
  const r = await fetch(
    "/api/cloud/expansions" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || "请求失败");
  return d;
}
function orderStatus(order: Data) {
  if (order.status === "ACTIVE") return "已开通";
  if (order.status === "CANCELLED") return "已取消";
  if (!order.payment_id) return "待核实收款";
  if (order.payment_status === "CLOSED") return "已关闭";
  if (order.payment_status === "PAID") {
    return order.payment_environment === "SANDBOX" ? "沙箱付款已确认" : "已付款，待开通";
  }
  return new Date(order.payment_expires_at).getTime() <= Date.now() ? "支付链接已过期" : "待支付";
}

export default function Expansions({ onPaid }: { onPaid?: () => void }) {
  useLanguage();
  const [data, setData] = useState<Data | null>(null),
    [quantity, setQuantity] = useState(20),
    [days, setDays] = useState(1),
    [quote, setQuote] = useState<(ExpansionQuote & { expires_at: string }) | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [message, setMessage] = useState(""),
    [checkout, setCheckout] = useState<Checkout | null>(null),
    [id, setId] = useState(() => crypto.randomUUID());
  async function load() {
    try {
      setData(await request());
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    load();
    const timer = setInterval(load, 30000);
    return () => clearInterval(timer);
  }, []);
  async function submit(order = false) {
    if (order && !quote) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const purchase = order && quote ? quote : { id, quantity, days };
      const result = await request(order ? "/orders" : "/quote", {
        id: purchase.id,
        quantity: purchase.quantity,
        days: purchase.days,
        expected_amount_fen: quote?.amount_fen,
      });
      if (order) {
        orderCreated();
        setMessage("订单已提交，核实收款后开通");
        await load();
      } else {
        setQuote({
          ...purchase,
          amount_fen: result.amount_fen,
          developer_pricing: result.developer_pricing,
          expires_at: result.expires_at,
        });
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function orderCreated() {
    setQuote(null);
    setId(crypto.randomUUID());
  }
  const change = (kind: string, value: number) => {
    kind === "quantity" ? setQuantity(value) : setDays(value);
    setQuote(null);
    setId(crypto.randomUUID());
  };
  return (
    <section className="cloud-card expansion-card">
      <h2>{t("实例扩容")}</h2>
      {error && (
        <p role="alert" className="cloud-error">
          {t(error)}
        </p>
      )}
      {message && <p role="status">{t(message)}</p>}
      {data && (
        <>
          <p>
            {t(
              "当前实例额度：{0}，已登记：{1}",
              data.entitlement.total_instances,
              data.entitlement.used_instances,
            )}
          </p>
          <p>
            {t(
              "基础 {0} + 扩容 {1}",
              data.entitlement.base_instances,
              data.entitlement.extra_instances,
            )}
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <div className="field-pair">
              <label>
                {t("增加实例数量")}
                <input
                  type="number"
                  min="1"
                  max={data.settings.max_instances}
                  value={quantity}
                  onChange={(e) => change("quantity", Number(e.target.value))}
                  disabled={busy}
                  required
                />
              </label>
              <label>
                {t("扩容天数")}
                <input
                  type="number"
                  min="1"
                  max={data.settings.max_days}
                  value={days}
                  onChange={(e) => change("days", Number(e.target.value))}
                  disabled={busy}
                  required
                />
              </label>
            </div>
            <p>{t("扩容独立到期，基础套餐需覆盖扩容期限。到期保留环境数据。")}</p>
            <button className="primary" disabled={busy}>
              {t("计算费用")}
            </button>
          </form>
          {quote && (
            <div className="expansion-quote">
              <strong>
                {t(quote.developer_pricing ? "开发人员固定扩容价" : "本次费用")} ¥
                {(quote.amount_fen / 100).toFixed(2)}
              </strong>
              <p>{t("增加 {0} 个实例，使用 {1} 天", quote.quantity, quote.days)}</p>
              <p>
                {t("预计到期")} {new Date(quote.expires_at).toLocaleString(dateLocale())}
              </p>
              <div className="expansion-quote-actions">
                <button className="primary" disabled={busy} onClick={() => setCheckout({ quote })}>
                  {t("选择支付方式")}
                </button>
                <button className="secondary" disabled={busy} onClick={() => submit(true)}>
                  {t("提交扩容订单")}
                </button>
              </div>
            </div>
          )}
          <div className="expansion-history-grid">
            <details className="expansion-history" aria-labelledby="expansion-grants-title">
              <summary>
                <div>
                  <History size={18} />
                  <h3 id="expansion-grants-title">{t("扩容记录")}</h3>
                  <span className="expansion-count">{data.grants.length}</span>
                  <ChevronDown className="expansion-disclosure" size={18} />
                </div>
                <p>{t("查看已开通的实例额度与有效期")}</p>
              </summary>
              {data.grants.length ? (
                <ul className="expansion-rows">
                  {data.grants.map((g: Data) => (
                    <li key={g.id} className="expansion-row">
                      <div className="expansion-quantity">
                        <span className="expansion-row-icon">
                          <Layers size={18} />
                        </span>
                        <div>
                          <strong>+{g.quantity}</strong>
                          <small>{t("实例额度")}</small>
                        </div>
                      </div>
                      <div className="expansion-meta">
                        <span>{t("到期时间")}</span>
                        <time dateTime={g.expires_at}>
                          {new Date(g.expires_at).toLocaleDateString(dateLocale())}
                          <small>
                            {new Date(g.expires_at).toLocaleTimeString(dateLocale(), {
                              hour: "2-digit",
                              minute: "2-digit",
                              hour12: false,
                            })}
                          </small>
                        </time>
                      </div>
                      <span
                        className={`expansion-status ${!g.revoked && g.active ? "active" : "muted"}`}
                      >
                        {t(g.revoked ? "已撤销" : g.active ? "生效中" : "已到期")}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="expansion-empty">
                  <History size={26} />
                  <strong>{t("暂无扩容记录")}</strong>
                  <p>{t("扩容开通后，可在这里查看额度和到期时间。")}</p>
                </div>
              )}
            </details>
            <details className="expansion-history" aria-labelledby="expansion-orders-title">
              <summary>
                <div>
                  <Receipt size={18} />
                  <h3 id="expansion-orders-title">{t("扩容订单")}</h3>
                  <span className="expansion-count">{data.orders.length}</span>
                  <ChevronDown className="expansion-disclosure" size={18} />
                </div>
                <p>{t("查看扩容费用与开通进度")}</p>
              </summary>
              {data.orders.length ? (
                <ul className="expansion-rows">
                  {data.orders.map((o: Data) => (
                    <li key={o.id} className="expansion-row">
                      <div className="expansion-quantity">
                        <span className="expansion-row-icon">
                          <Receipt size={18} />
                        </span>
                        <div>
                          <strong>
                            +{o.quantity}
                            <small>{t("实例")}</small>
                          </strong>
                          <small>
                            {o.days} {t("天")}
                          </small>
                        </div>
                      </div>
                      <div className="expansion-meta">
                        <span>{t("订单金额")}</span>
                        <strong className="expansion-amount">
                          ¥{(o.amount_fen / 100).toFixed(2)}
                        </strong>
                      </div>
                      <div className="expansion-order-actions">
                        <span
                          className={`expansion-status ${o.status === "PENDING" ? "pending" : o.status === "ACTIVE" ? "active" : "muted"}`}
                        >
                          {t(orderStatus(o))}
                        </span>
                        {o.payment_id && (
                          <button
                            className="secondary"
                            onClick={() => setCheckout({ paymentId: o.payment_id })}
                          >
                            {t(o.payment_status === "PENDING" ? "继续支付 / 查单" : "查看结果")}
                          </button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="expansion-empty">
                  <Receipt size={26} />
                  <strong>{t("暂无扩容订单")}</strong>
                  <p>{t("提交扩容申请后，订单会显示在这里。")}</p>
                </div>
              )}
            </details>
          </div>
        </>
      )}
      {checkout && (
        <SubscriptionCheckout
          expansion={
            "quote" in checkout
              ? {
                  ...checkout,
                  onOrderCreated: () => {
                    orderCreated();
                    load();
                  },
                }
              : checkout
          }
          onClose={() => {
            setCheckout(null);
            load();
          }}
          onPaid={() => {
            load();
            onPaid?.();
          }}
        />
      )}
    </section>
  );
}
