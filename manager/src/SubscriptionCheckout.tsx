import React, { useEffect, useRef, useState } from "react";
import { CheckCircle2, ExternalLink, RefreshCw, X } from "lucide-react";
import { t, dateLocale, useLanguage } from "./i18n";
import { QRCodeSVG } from "qrcode.react";
import PaymentMethodIcon from "./PaymentMethodIcon";
type Row = Record<string, any>;
export type ExpansionQuote = {
  id: string;
  quantity: number;
  days: number;
  amount_fen: number;
  developer_pricing?: boolean;
};
type ExpansionCheckout =
  { quote: ExpansionQuote; onOrderCreated: () => void } | { paymentId: string };
type CheckoutProps = {
  onClose: () => void;
  onPaid: () => void;
} & ({ plan: Row | null; expansion?: never } | { plan?: never; expansion: ExpansionCheckout });

async function request(path: string, body?: unknown, group: "payments" | "expansions" = "payments") {
  const r = await fetch(
    `/api/cloud/${group}/${path}`,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const value = await r.json();
  if (!r.ok) throw new Error(value.error || "请求失败");
  return value;
}
const statusName = (o: Row) =>
  o.status === "PAID"
    ? "已支付"
    : o.status === "CLOSED"
      ? "已关闭"
      : new Date(o.expires_at).getTime() < Date.now()
        ? "支付链接已过期"
        : "待支付";
export default function SubscriptionCheckout({ plan, expansion, onClose, onPaid }: CheckoutProps) {
  useLanguage();
  const [orders, setOrders] = useState<Row[]>([]),
    [order, setOrder] = useState<Row | null>(null),
    [options, setOptions] = useState<Row | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [visible, setVisible] = useState(!!expansion);
  const [provider, setProvider] = useState("ALIPAY");
  const expansionQuote = expansion && "quote" in expansion ? expansion.quote : null;
  const paymentId = expansion && "paymentId" in expansion ? expansion.paymentId : null;
  const planFulfilled =
    !expansion &&
    order?.status === "PAID" &&
    order.environment === "PRODUCTION" &&
    !!order.fulfilled_at;
  const expansionAwaitingActivation =
    !!expansion &&
    order?.status === "PAID" &&
    order.environment !== "SANDBOX" &&
    !order.fulfilled_at;
  const awaitingResult =
    order?.status === "PENDING" ||
    (order?.status === "PAID" &&
      order.environment === "PRODUCTION" &&
      !order.fulfilled_at);
  const title = expansion ? "扩容支付" : "套餐开通 / 续费";
  const titleId = expansion ? "expansion-payment-title" : "subscription-title";
  const requestIds = useRef<Record<string, string>>({}),
    dialog = useRef<HTMLDialogElement>(null),
    working = useRef(false),
    paidCallback = useRef(onPaid),
    paidIds = useRef(new Set<string>());
  paidCallback.current = onPaid;
  async function load() {
    try {
      const [list, opts] = await Promise.all([
        expansion ? Promise.resolve([]) : request("orders"),
        request("options"),
      ]);
      if (!expansion) setOrders(list);
      setOptions(opts);
      setProvider((current) =>
        (current === "WECHAT" ? opts.wechat : opts.alipay)
          ? current
          : opts.wechat
            ? "WECHAT"
            : "ALIPAY",
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    if (paymentId) act(() => request(`orders/${paymentId}/checkout`, {}));
    else load();
  }, []);
  useEffect(() => {
    if (plan) {
      requestIds.current = {};
      setOrder(null);
      setError("");
      setVisible(true);
    }
  }, [plan]);
  useEffect(() => {
    if (visible) dialog.current?.showModal();
    else dialog.current?.close();
  }, [visible]);
  async function openAccount(id: string) {
    try {
      await request("orders/" + id + "/account", {});
    } catch {
      setError(t("无法打开个人中心，请在官网查看。"));
    }
  }
  function received(value: Row) {
    setOrder(value);
    const fulfilled = value.environment === "SANDBOX" || value.fulfilled_at;
    if (
      value.status === "PAID" &&
      fulfilled &&
      !paidIds.current.has(value.id)
    ) {
      paidIds.current.add(value.id);
      paidCallback.current();
      // Alipay already opens the return page. QR payments stay in Manager.
      if (
        !expansion &&
        order &&
        order.id === value.id &&
        awaitingResult &&
        value.provider === "WECHAT" &&
        value.environment === "PRODUCTION" &&
        value.fulfilled_at
      )
        void openAccount(value.id);
      if (!expansion) load();
    }
  }
  async function act(action: () => Promise<Row>) {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setError("");
    try {
      received(await action());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      working.current = false;
    }
  }
  useEffect(() => {
    if (!visible || !order || !awaitingResult) return;
    const timer = setInterval(() => {
      if (!working.current) act(() => request(`orders/${order.id}/check`, {}));
    }, 7000);
    return () => clearInterval(timer);
  }, [visible, order?.id, awaitingResult]);
  function close() {
    if (working.current) return;
    setVisible(false);
    onClose();
    if (!expansion) load();
  }
  async function create() {
    if (expansion && "quote" in expansion) {
      const { id, days, quantity, amount_fen } = expansion.quote;
      await act(async () => {
        const value = await request(
          "checkout",
          { id, quantity, days, expected_amount_fen: amount_fen, provider },
          "expansions",
        );
        expansion.onOrderCreated();
        return value;
      });
      return;
    }
    if (!plan) return;
    requestIds.current[provider] ||= crypto.randomUUID();
    await act(() =>
      request("orders", {
        request_id: requestIds.current[provider],
        plan_id: plan.id,
        expected_amount_fen: plan.price_fen,
        provider,
      }),
    );
    load();
  }
  async function resume(row: Row) {
    setOrder(row);
    setVisible(true);
    setError("");
    await act(() => request(`orders/${row.id}/checkout`, {}));
  }
  return (
    <>
      {!expansion && (
        <section className="panel subscription-orders">
          <div className="panel-heading">
            <div>
              <h2>{t("套餐订单")}</h2>
              <p>{t("支付后自动开通，可在这里继续付款或确认结果。")}</p>
            </div>
            <button className="secondary" onClick={load}>
              <RefreshCw size={15} />
              {t("刷新")}
            </button>
          </div>
          {!visible && error && (
            <p role="alert" className="cloud-error">
              {t(error)}
            </p>
          )}
          {orders.length ? (
            <div className="subscription-order-list">
              {orders.map((row) => (
                <div className="subscription-order-row" key={row.id}>
                  <div>
                    <strong>{row.subject}</strong>
                    <small>
                      {row.order_no} · {t(row.provider === "WECHAT" ? "微信支付" : "支付宝")}
                    </small>
                    <small>{new Date(row.created_at).toLocaleString(dateLocale())}</small>
                  </div>
                  <strong>¥{(row.amount_fen / 100).toFixed(2)}</strong>
                  <span>{t(statusName(row))}</span>
                  <button className="secondary" disabled={busy} onClick={() => resume(row)}>
                    {t(row.status === "PENDING" ? "继续支付 / 查单" : "查看结果")}
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <p>{t("暂无套餐订单")}</p>
          )}
        </section>
      )}
      <dialog
        ref={dialog}
        className="billing-purchase subscription-dialog"
        onCancel={(e) => {
          e.preventDefault();
          close();
        }}
        aria-labelledby={titleId}
      >
        <div className="panel-heading">
          <h2 id={titleId}>{t(title)}</h2>
          <button className="icon-button" disabled={busy} onClick={close} aria-label={t("关闭")}>
            <X size={18} />
          </button>
        </div>
        {!expansion && (order ? order.developer_pricing : options?.developer_pricing) && (
          <p className="billing-hint">{t("开发人员账号：本单实付 ¥0.01，套餐权益不变。")}</p>
        )}
        {(order
          ? order.environment
          : provider === "ALIPAY"
            ? options?.environment
            : "PRODUCTION") === "SANDBOX" && (
          <p className="billing-hint">
            {t(
              expansion
                ? "当前为支付宝沙箱，测试付款不会增加实例额度。"
                : "当前为支付宝沙箱，测试付款不会开通真实套餐。",
            )}
          </p>
        )}
        {!order && (expansionQuote || plan) && (
          <>
            <div className="subscription-total">
              <strong>
                {t(
                  expansionQuote
                    ? expansionQuote.developer_pricing
                      ? "开发人员固定扩容价"
                      : "实例扩容"
                    : plan?.name,
                )}
              </strong>
              <b>
                ¥
                {(
                  (expansionQuote?.amount_fen ??
                    (options?.developer_pricing ? 1 : plan?.price_fen)) / 100
                ).toFixed(2)}
              </b>
            </div>
            {expansionQuote ? (
              <p>
                {t("增加 {0} 个实例，使用 {1} 天", expansionQuote.quantity, expansionQuote.days)}
              </p>
            ) : (
              <>
                <p>
                  {t("包含 {0} 个实例", plan?.instance_limit)} · {plan?.days} {t("天")}
                </p>
                <p>{t("未到期的正式套餐从原到期时间续期，其他情况从付款确认时开始。")}</p>
              </>
            )}
            <fieldset
              disabled={busy}
              style={{
                border: "1px solid var(--border, #ddd)",
                borderRadius: 10,
                padding: 14,
                margin: "16px 0",
              }}
            >
              <legend>{t("支付方式")}</legend>
              {options?.alipay && (
                <label
                  style={{ display: "inline-flex", alignItems: "center", gap: 7, marginRight: 20 }}
                >
                  <input
                    type="radio"
                    name={expansion ? "expansion-provider" : "subscription-provider"}
                    checked={provider === "ALIPAY"}
                    onChange={() => setProvider("ALIPAY")}
                  />
                  <PaymentMethodIcon provider="ALIPAY" />
                  {t("支付宝")}
                </label>
              )}
              {options?.wechat && (
                <label style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
                  <input
                    type="radio"
                    name={expansion ? "expansion-provider" : "subscription-provider"}
                    checked={provider === "WECHAT"}
                    onChange={() => setProvider("WECHAT")}
                  />
                  <PaymentMethodIcon provider="WECHAT" />
                  {t("微信支付")}
                </label>
              )}
            </fieldset>
            <p>{t(expansion ? "支付确认后自动开通扩容。" : "支付确认后自动更新套餐权益。")}</p>
            <button
              className="primary"
              disabled={busy || !(provider === "WECHAT" ? options?.wechat : options?.alipay)}
              onClick={create}
            >
              {t(busy ? "处理中…" : "确认订单")}
            </button>
            {options && !options.alipay && !options.wechat && <p>{t("在线支付暂未启用")}</p>}
          </>
        )}
        {!order && paymentId && (
          <button
            className="secondary"
            disabled={busy}
            onClick={() => act(() => request(`orders/${paymentId}/checkout`, {}))}
          >
            {t(busy ? "处理中…" : "重试")}
          </button>
        )}
        {order && (
          <>
            <div className="subscription-total">
              <strong>{order.subject}</strong>
              <b>¥{(order.amount_fen / 100).toFixed(2)}</b>
            </div>
            <small className="subscription-number">{order.order_no}</small>
            <p>{t(order.provider === "WECHAT" ? "微信支付" : "支付宝")}</p>
            {expansionAwaitingActivation ? (
              <>
                <p>{t("款项已到账，系统会在套餐满足扩容条件后自动开通。")}</p>
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => act(() => request(`orders/${order.id}/check`, {}))}
                >
                  {t("刷新")}
                </button>
              </>
            ) : order.status === "PAID" && awaitingResult ? (
              <p>{t("已支付")}</p>
            ) : order.status === "PAID" ? (
              <div className="subscription-success">
                <CheckCircle2 size={32} />
                <strong>
                  {t(
                    order.environment === "SANDBOX"
                      ? "沙箱付款已确认"
                      : expansion
                        ? "支付成功，扩容已开通"
                        : "支付成功，套餐已开通 / 续费",
                  )}
                </strong>
                {planFulfilled && (
                  <>
                    <button
                      className="primary"
                      type="button"
                      onClick={() => void openAccount(order.id)}
                    >
                      <ExternalLink size={16} />
                      {t("前往个人中心查看 API Key 和套餐有效期")}
                    </button>
                    <small>{t("请在系统浏览器中登录购买套餐的账号。")}</small>
                  </>
                )}
              </div>
            ) : order.status === "CLOSED" ? (
              <p>
                {t(expansion ? "订单已关闭，请重新提交扩容订单。" : "订单已关闭，请重新选择套餐。")}
              </p>
            ) : (
              <>
                <p>
                  {t(
                    order.provider === "WECHAT"
                      ? "请使用手机微信扫一扫付款，本窗口会自动确认结果。"
                      : "请在支付宝收银台完成付款，本窗口会自动确认结果。",
                  )}
                </p>
                {order.provider === "WECHAT" &&
                  order.code_url &&
                  new Date(order.expires_at).getTime() > Date.now() && (
                    <div style={{ textAlign: "center", margin: "16px 0" }}>
                      <QRCodeSVG
                        value={order.code_url}
                        title={t("微信支付二维码")}
                        size={224}
                        marginSize={4}
                        level="M"
                        style={{
                          background: "white",
                          borderRadius: 8,
                          maxWidth: "100%",
                          height: "auto",
                        }}
                      />
                    </div>
                  )}
                <p>
                  {t("订单有效期至")} {new Date(order.expires_at).toLocaleString(dateLocale())}
                </p>
                <div className="subscription-actions">
                  {order.provider !== "WECHAT" && (
                    <button
                      className="primary"
                      disabled={busy || !order.payment_url}
                      onClick={() => act(() => request(`orders/${order.id}/open`, {}))}
                    >
                      <ExternalLink size={16} />
                      {t("打开支付宝收银台")}
                    </button>
                  )}
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => act(() => request(`orders/${order.id}/check`, {}))}
                  >
                    {t("我已支付，刷新结果")}
                  </button>
                </div>
                {!(order.provider === "WECHAT" ? order.code_url : order.payment_url) && (
                  <p>
                    {t(
                      expansion
                        ? "支付链接已过期，请先查询支付结果。"
                        : "支付链接已过期，可查单确认结果后重新选择套餐。",
                    )}
                  </p>
                )}
              </>
            )}
          </>
        )}
        {error && (
          <p role="alert" className="cloud-error">
            {t(error)}
          </p>
        )}
        <button className="secondary subscription-close" disabled={busy} onClick={close}>
          {t(order?.status === "PAID" && !awaitingResult ? "完成" : "稍后处理")}
        </button>
      </dialog>
    </>
  );
}
