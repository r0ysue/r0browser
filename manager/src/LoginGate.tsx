import { InternationalRegion } from "./region";
import CloudModeSwitcher from "./CloudModeSwitcher";
import NetworkCheck from "./NetworkCheck";
import { t as tr, useLanguage, LanguageSwitcher } from "./i18n";
import { RegistrationTrialNotice, trialExpiry } from "./RegistrationTrialNotice";
import React, { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Eye,
  EyeOff,
  Fingerprint,
  Layers,
  LoaderCircle,
  ShieldCheck,
  CheckCircle2,
} from "lucide-react";
import "./login.css";

const SESSION_POLL_MS = 30_000;
const SESSION_RETRY_MS = 3_000;
const SESSION_TIMEOUT_MS = 35_000;
const SESSION_CHECK_ERROR = "暂时无法验证登录状态，请重试。";

type Session = {
  mode?: string;
  signed_in: boolean;
  required: boolean;
  error?: string;
  user?: {
    id?: string;
    name: string;
    email: string;
  };
};
type TrialDetails = { hours: number; connection_limit: number };
type RegistrationResult = {
  registration_trial?: TrialDetails & { expires_at: string };
};
async function request<T = Session>(
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(
    "/api/cloud/" + path,
    body === undefined
      ? { signal }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "无法连接账号服务，请稍后重试");
  return data;
}
export default function LoginGate({
  children,
}: {
  children: (
    user: NonNullable<Session["user"]>,
    onSessionChange: () => void,
    connectionNotice: React.ReactNode,
    trialWelcome: boolean,
  ) => React.ReactNode;
}) {
  useLanguage();
  const [session, setSession] = useState<Session | null>(null);
  const [connectionError, setConnectionError] = useState("");
  const [register, setRegister] = useState(false),
    [email, setEmail] = useState(""),
    [message, setMessage] = useState("");
  const [checking, setChecking] = useState(true),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [visible, setVisible] = useState(false);
  const generation = useRef(0);
  const submitting = useRef(false);
  const activeCheck = useRef<AbortController | null>(null);
  const retryTimer = useRef<number | undefined>(undefined);
  const checkFailures = useRef(0);
  const [welcomeUser, setWelcomeUser] = useState<string>();
  const [registered, setRegistered] = useState(false);
  const [trialOffer, setTrialOffer] = useState<TrialDetails | null>(null);
  const [issuedTrial, setIssuedTrial] = useState<RegistrationResult["registration_trial"]>();
  const [recover, setRecover] = useState(false),
    [resetDone, setResetDone] = useState(false);
  const successRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (registered || resetDone) {
      successRef.current?.focus();
      successRef.current?.scrollIntoView({
        block: "center",
        behavior: "smooth",
      });
    }
  }, [registered, resetDone]);
  useEffect(() => {
    if (!register) return;
    let current = true;
    request<TrialDetails & { enabled: boolean }>("registration-trial")
      .then((offer) => {
        if (current && offer.enabled) setTrialOffer(offer);
      })
      .catch(() => {});
    return () => {
      current = false;
    };
  }, [register]);
  const [sending, setSending] = useState(false),
    [cooldown, setCooldown] = useState(0);
  useEffect(() => {
    if (!cooldown) return;
    const timer = setTimeout(() => setCooldown(cooldown - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);
  async function sendCode() {
    const field = document.getElementById("login-email") as HTMLInputElement;
    if (!field.reportValidity()) return;
    setSending(true);
    setError("");
    setMessage("");
    try {
      await request(recover ? "recovery-code" : "register-code", { email });
      setCooldown(60);
      setMessage(
        recover
          ? "如果该邮箱已注册，验证码将发送到邮箱，10 分钟内有效。"
          : "验证码已发送，10 分钟内有效。",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
  }
  function receiveSession(next: Session) {
    if (typeof next?.required !== "boolean" || typeof next.signed_in !== "boolean") {
      throw new Error("暂时无法读取账号信息，请重试。");
    }
    if (next.required && next.signed_in && !next.user) {
      // A failed profile lookup can leave the saved session valid.
      setSession((current) => (current?.signed_in && current.user ? current : next));
      return next.error || "暂时无法读取账号信息，请重试。";
    }
    if (!next.signed_in) setWelcomeUser(undefined);
    setSession(next);
    setConnectionError("");
    setError(next.error || "");
    return "";
  }
  function cancelSessionCheck() {
    window.clearTimeout(retryTimer.current);
    activeCheck.current?.abort();
    activeCheck.current = null;
    checkFailures.current = 0;
  }
  async function refresh(background = false) {
    if (submitting.current || activeCheck.current) return;
    window.clearTimeout(retryTimer.current);
    const controller = new AbortController();
    activeCheck.current = controller;
    const timeout = window.setTimeout(() => controller.abort(), SESSION_TIMEOUT_MS);
    let failure: string;
    try {
      const next = await request("info", undefined, controller.signal);
      if (activeCheck.current !== controller) return;
      failure = receiveSession(next);
    } catch {
      failure = SESSION_CHECK_ERROR;
    } finally {
      window.clearTimeout(timeout);
    }
    if (activeCheck.current !== controller) return;
    activeCheck.current = null;
    setChecking(false);
    if (!failure) {
      checkFailures.current = 0;
      return;
    }
    const firstFailure = ++checkFailures.current === 1;
    if (!background || !firstFailure) setConnectionError(failure);
    if (firstFailure) {
      retryTimer.current = window.setTimeout(() => void refresh(true), SESSION_RETRY_MS);
    }
  }
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(true), SESSION_POLL_MS);
    function recheckAfterReconnect() {
      if (checkFailures.current) void refresh(true);
    }
    window.addEventListener("online", recheckAfterReconnect);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("online", recheckAfterReconnect);
      cancelSessionCheck();
      generation.current++;
    };
  }, []);
  function retrySessionCheck() {
    if (submitting.current) return;
    setChecking(true);
    void refresh();
  }
  function onSessionChange() {
    cancelSessionCheck();
    setSession(null);
    setWelcomeUser(undefined);
    setConnectionError("");
    retrySessionCheck();
  }
  async function login(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    submitting.current = true;
    cancelSessionCheck();
    setChecking(false);
    setBusy(true);
    setWelcomeUser(undefined);
    setError("");
    const version = ++generation.current;
    try {
      if (recover) {
        await request("recovery-reset", {
          email: body.email,
          code: body.code,
          password: body.password,
        });
        setRecover(false);
        setVisible(false);
        setMessage("");
        setResetDone(true);
      } else if (register) {
        const result = await request<RegistrationResult>("register", {
          email: body.email,
          password: body.password,
          name: body.name,
          code: body.code,
        });
        if (version !== generation.current) return;
        if (result.registration_trial) {
          try {
            const next = await request("login", {
              email: body.email,
              password: body.password,
            });
            if (version !== generation.current) return;
            if (
              !next.signed_in ||
              !next.user?.id ||
              next.user.email.toLowerCase() !== String(body.email).toLowerCase()
            ) {
              throw new Error(next.error || tr("暂时无法读取账号信息，请重试。"));
            }
            receiveSession(next);
            setRegister(false);
            setVisible(false);
            setWelcomeUser(next.user.id);
            setRegistered(false);
            setIssuedTrial(undefined);
            return;
          } catch (e) {
            if (version !== generation.current) return;
            setError(tr("注册已完成，自动登录失败，请手动登录。") + " " + (e as Error).message);
          }
        }
        setIssuedTrial(result.registration_trial);
        setRegister(false);
        setVisible(false);
        setMessage("");
        setRegistered(true);
      } else {
        const next = await request("login", body);
        if (version === generation.current) {
          setRegistered(false);
          setIssuedTrial(undefined);
          const failure = receiveSession(next);
          if (failure) setConnectionError(failure);
        }
      }
    } catch (e) {
      if (version === generation.current) setError((e as Error).message);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  const user: Session["user"] =
    session?.required === false
      ? session.user || { name: tr("本地开发"), email: "local@r0.local" }
      : session?.signed_in
        ? session.user
        : undefined;
  if (user) {
    const notice = connectionError && (
      <div className="session-connection-notice">
        <span role="status">{tr("暂时无法验证登录状态，正在重试…")}</span>
        <button className="secondary" type="button" disabled={checking} onClick={retrySessionCheck}>
          {tr("重新检查连接")}
        </button>
      </div>
    );
    return (
      <InternationalRegion.Provider value={session?.mode === "global"}>
        {children(user, onSessionChange, notice, Boolean(welcomeUser && welcomeUser === user.id))}
      </InternationalRegion.Provider>
    );
  }

  const showLoginForm = session?.signed_in === false;
  const formError = error || connectionError;
  const formTitle = recover ? "找回密码" : register ? "创建账号" : "欢迎回来";
  return (
    <div className="login-shell">
      <section className="login-story" aria-label={tr("R0Browser 产品介绍")}>
        <div className="login-wordmark">
          <img src="/favicon.svg" alt="" />
          R0Browser
        </div>

        <div className="login-art" aria-hidden="true">
          <div className="login-orbit" />
          <div className="login-art-card">
            <span>
              YOUR WORKSPACE <Layers size={18} />
            </span>
            <Fingerprint size={70} />
            <strong>{tr("独立身份，有序工作。")}</strong>
            <div>
              <i />
              {tr("项目工作")}
              <small>{tr("独立会话")}</small>
            </div>
            <div>
              <i />
              {tr("资料整理")}
              <small>{tr("固定指纹")}</small>
            </div>
            <div>
              <i />
              {tr("测试环境")}
              <small>{tr("专属配置")}</small>
            </div>
          </div>
          <span className="login-art-badge">
            <ShieldCheck size={18} />
            {tr("会话保存在本机")}
          </span>
        </div>

        <div className="login-story-copy">
          <span>ONE SPACE. EVERY POSSIBILITY.</span>
          <h1>
            {tr("每一个环境，")}
            <br />
            {tr("都是新的可能。")}
          </h1>
          <p>
            {tr("集中管理浏览器环境、代理与指纹配置。")}
            <br />
            {tr("让日常工作独立、有序，随时继续。")}
          </p>
        </div>

        <div className="login-story-footer">
          {tr("独立环境")}
          <b>·</b>
          {tr("本地会话")}
          <b>·</b>
          {tr("稳定指纹")}
        </div>
      </section>

      <section className="login-side">
        <header>
          <div className="login-wordmark">
            <img src="/favicon.svg" alt="" />
            R0Browser
          </div>
          <CloudModeSwitcher />
          <LanguageSwitcher />
        </header>

        <div className="login-form-wrap">
          <span className="login-kicker">WELCOME TO R0BROWSER</span>
          <h2>{tr(!showLoginForm && connectionError ? "暂时无法验证登录状态" : formTitle)}</h2>
          {showLoginForm && (
            <p className="login-intro">
              {recover
                ? tr("通过邮箱验证码验证身份，设置新的登录密码。")
                : register
                  ? tr("使用邮箱注册，开启你的浏览器工作空间。")
                  : tr("登录账号，进入你的浏览器工作空间。")}
            </p>
          )}

          {register && trialOffer && (
            <RegistrationTrialNotice title={tr("注册即送新人体验券")}>
              <p>
                {tr(
                  "免费试用 {0} 小时 · 最多同时在线 {1} 个连接",
                  trialOffer.hours,
                  trialOffer.connection_limit,
                )}
              </p>
              <p>
                {tr("邮箱验证后自动生效，可保存 {0} 个浏览器环境。", trialOffer.connection_limit)}
              </p>
            </RegistrationTrialNotice>
          )}

          {(registered || resetDone) && (
            <div className="registration-success" role="status" tabIndex={-1} ref={successRef}>
              <CheckCircle2 size={26} />
              <div>
                <strong>
                  {resetDone
                    ? tr("密码重置成功！")
                    : issuedTrial
                      ? tr("注册成功 · 新人体验券已到账")
                      : tr("注册成功，欢迎加入 R0Browser！")}
                </strong>
                {!resetDone && issuedTrial && (
                  <>
                    <p>
                      {tr(
                        "免费试用 {0} 小时 · 最多同时在线 {1} 个连接",
                        issuedTrial.hours,
                        issuedTrial.connection_limit,
                      )}
                    </p>
                    <p>{tr("试用到期时间 {0}", trialExpiry(issuedTrial.expires_at))}</p>
                  </>
                )}
                <p>
                  {resetDone
                    ? tr("请使用新密码登录，原有登录会话已失效。")
                    : tr("邮箱验证已完成。请使用下方邮箱和密码登录。")}
                </p>
              </div>
            </div>
          )}

          {message && (
            <p className="login-note" role="status">
              {tr(message)}
            </p>
          )}

          {!showLoginForm && connectionError && (
            <div>
              <p className="login-error" role="alert">
                {tr(connectionError)}
              </p>
              <button
                className="login-submit"
                type="button"
                disabled={checking}
                onClick={retrySessionCheck}
              >
                {tr(checking ? "正在检查登录状态…" : "重新检查连接")}
              </button>
            </div>
          )}
          {!showLoginForm && !connectionError && (
            <div className="login-loading" role="status">
              <LoaderCircle className="spin" size={22} />
              {tr("正在检查登录状态…")}
            </div>
          )}
          {showLoginForm && (
            <form key={recover ? "recover" : register ? "register" : "login"} onSubmit={login}>
              {register && (
                <>
                  <label htmlFor="register-name">{tr("昵称")}</label>
                  <input
                    id="register-name"
                    name="name"
                    placeholder={tr("请输入昵称")}
                    maxLength={80}
                    autoComplete="nickname"
                    required
                    disabled={busy}
                  />
                </>
              )}

              <label htmlFor="login-email">{tr("邮箱地址")}</label>
              <input
                id="login-email"
                name="email"
                type="email"
                placeholder={tr("请输入邮箱地址")}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                maxLength={254}
                autoComplete="username"
                required
                disabled={busy}
              />

              <div className="password-heading">
                <label htmlFor="login-password">{recover ? tr("新密码") : tr("密码")}</label>
                {!register && !recover && (
                  <button
                    type="button"
                    disabled={busy || sending}
                    onClick={() => {
                      setRecover(true);
                      setRegistered(false);
                      setResetDone(false);
                      setError("");
                      setMessage("");
                      setVisible(false);
                    }}
                  >
                    {tr("找回密码")}
                  </button>
                )}
              </div>
              <div className="login-password">
                <input
                  id="login-password"
                  name="password"
                  type={visible ? "text" : "password"}
                  placeholder={register || recover ? tr("请设置 12–72 位密码") : tr("请输入密码")}
                  minLength={register || recover ? 12 : undefined}
                  maxLength={72}
                  autoComplete={register || recover ? "new-password" : "current-password"}
                  required
                  disabled={busy}
                />
                <button
                  type="button"
                  aria-label={visible ? tr("隐藏密码") : tr("显示密码")}
                  aria-pressed={visible}
                  onClick={() => setVisible(!visible)}
                >
                  {visible ? <EyeOff size={19} /> : <Eye size={19} />}
                </button>
              </div>

              {(register || recover) && (
                <>
                  <label htmlFor="register-code">{tr("邮箱验证码")}</label>
                  <div className="registration-code">
                    <input
                      id="register-code"
                      name="code"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      pattern="[0-9]{6}"
                      maxLength={6}
                      placeholder={tr("6 位验证码")}
                      required
                      disabled={busy}
                    />
                    <button
                      type="button"
                      disabled={busy || sending || cooldown > 0}
                      onClick={sendCode}
                    >
                      {sending
                        ? tr("正在发送…")
                        : cooldown
                          ? tr("{0} 秒后重发", cooldown)
                          : tr("获取验证码")}
                    </button>
                  </div>
                </>
              )}

              {formError && (
                <p className="login-error" role="alert">
                  {tr(formError)}
                </p>
              )}

              <button className="login-submit" disabled={busy}>
                {busy ? (
                  <>
                    <LoaderCircle className="spin" size={18} />
                    {recover ? tr("正在重置…") : register ? tr("正在注册…") : tr("正在登录…")}
                  </>
                ) : (
                  <>
                    {recover ? tr("重置密码") : register ? tr("注册账号") : tr("登 录")}
                    <ArrowRight size={18} />
                  </>
                )}
              </button>

              <p className="login-note">
                <ShieldCheck size={16} />
                {recover
                  ? tr("新密码只需输入一次")
                  : register
                    ? tr(
                        trialOffer
                          ? "体验套餐生效后自动登录并显示 API Key"
                          : "注册完成后即可登录管理器",
                      )
                    : tr("登录后自动登记当前设备")}
              </p>
            </form>
          )}

          {(showLoginForm || connectionError) && (
            <div className="login-support">
              {showLoginForm && formError && (
                <button type="button" disabled={busy || checking} onClick={retrySessionCheck}>
                  {tr("重新检查连接")}
                </button>
              )}
              {session?.mode !== "local" && <NetworkCheck disabled={busy || sending} />}
            </div>
          )}

          {showLoginForm && (
            <div className="login-register">
              <p>
                {recover ? tr("想起密码了？") : register ? tr("已有账号？") : tr("还没有账号？")}{" "}
                <button
                  type="button"
                  disabled={busy || checking || sending}
                  onClick={() => {
                    setResetDone(false);
                    setRegistered(false);
                    setTrialOffer(null);
                    if (recover) {
                      setRecover(false);
                    } else {
                      setRegister(!register);
                    }
                    setError("");
                    setMessage("");
                    setVisible(false);
                  }}
                >
                  {register || recover ? tr("返回登录") : tr("注册账号")} <ArrowRight size={15} />
                </button>
              </p>
            </div>
          )}
        </div>
        <footer>{tr("R0Browser · 让工作各就各位")}</footer>
      </section>
    </div>
  );
}
