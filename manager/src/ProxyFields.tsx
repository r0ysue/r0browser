import React, { useEffect, useRef, useState } from "react";
import { LoaderCircle, RefreshCw, Zap } from "lucide-react";
import { t as tr } from "./i18n";
import Field from "./Field";
import { normalizeProxyServer } from "./proxyScheme";

// The proxy that a form is about. The environment and the library of proxies
// use the same fields, so the panel of the environment and the form of the
// library work in the same way.
export type ProxyFieldsValue = {
  server: string;
  username: string;
  password: string;
  refresh_url: string;
  preproxy: string;
  preproxy_username: string;
  preproxy_password: string;
};

// The hop that carries the connection to the proxy.
export type Preproxy = {
  server: string;
  username: string;
  password: string;
};

// The protocols a proxy can speak. A SOCKS5 proxy resolves the name of the
// target itself on every path of the manager and of the kernel, so there is
// one SOCKS5 and it is written the way the kernel reads it.
const SCHEMES = [
  { value: "socks5", label: "SOCKS5" },
  { value: "http", label: "HTTP" },
  { value: "https", label: "HTTPS" },
];

type CheckResult = {
  ip: string;
  country: string;
  city: string;
  isp: string;
  timezone: string;
  route: string;
  preproxy: string;
  preproxy_username: string;
  preproxy_password: string;
  site_name: string;
};

// Every form of a proxy gets its own name for the choice of the kind of the
// address, so two forms on one page do not change each other.
let formCount = 0;

// The parts of an address of a proxy.
export function splitServer(server: string) {
  const text = String(server || "").trim();
  const match = text.match(/^([a-z0-9]+):\/\/(.*)$/i);
  const scheme = match ? match[1].toLowerCase() : "http";
  const rest = match ? match[2] : text;
  const at = rest.lastIndexOf("@");
  const hostPort = at >= 0 ? rest.slice(at + 1) : rest;
  const bracketed = hostPort.match(/^\[([^\]]+)\]:(\d+)$/);
  if (bracketed) return { scheme, host: bracketed[1], port: bracketed[2] };
  const plain = hostPort.match(/^(.*):(\d+)$/);
  if (plain) return { scheme, host: plain[1], port: plain[2] };
  return { scheme, host: hostPort, port: "" };
}

// The parts of a proxy put back into one address.
export function buildServer(scheme: string, host: string, port: string) {
  const name = host.includes(":") && !host.startsWith("[") ? `[${host}]` : host;
  return port ? `${scheme}://${name}:${port}` : `${scheme}://${name}`;
}

// The kind of an address, told by the address itself.
function kindOf(host: string) {
  const text = String(host || "").trim();
  if (!text) return "ipv4";
  return text.includes(":") ? "ipv6" : "ipv4";
}

async function post(path: string, body: unknown) {
  const response = await fetch("/api/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || tr("请求失败"));
  }
  return data;
}

type CheckProps = {
  value: ProxyFieldsValue;
  // The proxy of the library that the environment points at. Its connection
  // and its credential come from there.
  proxyId?: string;
  // The environment that owns the proxy.
  profileId?: string;
  // The proxy of the library that is being changed. Its saved credential is
  // used when the form carries none.
  savedProxyId?: string;
  onPreproxyFound?: (hop: Preproxy) => void;
  // Called once the proxy has answered, so the place of its exit address can
  // be read while the check is still on screen. The hop that carries the
  // connection travels with it, because the form has not taken it over yet.
  onLocated?: (hop: Preproxy) => void | Promise<void>;
  notify: (message: string) => void;
  notifyError: (error: Error) => void;
};

// The check of a proxy. The request travels over the proxy, so the answer
// belongs to the proxy and not to this computer. The way that works is
// returned with it, so the hop that carries the connection can be kept.
export function ProxyCheck({
  value,
  proxyId = "",
  profileId = "",
  savedProxyId = "",
  onPreproxyFound,
  onLocated,
  notify,
  notifyError,
}: CheckProps) {
  const [checking, setChecking] = useState(false);
  const [site, setSite] = useState("cip");
  const [sites, setSites] = useState<{ id: string; name: string }[]>([]);
  const [result, setResult] = useState<CheckResult | null>(null);

  useEffect(() => {
    fetch("/api/proxy-sites")
      .then((response) => response.json())
      .then((data) => setSites(data.sites || []))
      .catch(() => setSites([]));
  }, []);

  const check = async () => {
    setChecking(true);
    setResult(null);
    try {
      const answer = (await post("proxy-check", {
        proxy_server: normalizeProxyServer(value.server),
        proxy_username: value.username,
        proxy_password: value.password || "",
        proxy_id: proxyId,
        profile_id: profileId,
        proxy_preproxy: value.preproxy || "",
        saved_proxy_id: savedProxyId,
        site,
      })) as CheckResult;
      setResult(answer);
      if (answer.preproxy && !value.preproxy && onPreproxyFound) {
        // The proxy of the provider sits behind the proxy of the machine, so
        // the hop is kept and the connection goes over it.
        onPreproxyFound({
          server: answer.preproxy,
          username: answer.preproxy_username || "",
          password: answer.preproxy_password || "",
        });
      }
      // The proxy answers, so the place of its exit address is read at once
      // and the summary of the environment shows it without waiting for a
      // save.
      await onLocated?.({
        server: answer.preproxy || value.preproxy || "",
        username: answer.preproxy_username || value.preproxy_username || "",
        password: answer.preproxy_password || value.preproxy_password || "",
      });
      notify(tr("代理可用，出口地址 {0}", answer.ip));
    } catch (error) {
      notifyError(error as Error);
    } finally {
      setChecking(false);
    }
  };

  return (
    <Field label={tr("代理 IP 检测")}>
      <div className="geo-row">
        <select value={site} onChange={(event) => setSite(event.target.value)}>
          {sites.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="secondary"
          onClick={check}
          disabled={checking || !value.server}
        >
          {checking ? <LoaderCircle size={15} /> : <Zap size={15} />}
          {checking ? tr("正在检测…") : tr("测试代理 IP")}
        </button>
      </div>
      {result && (
        <small className="proxy-result">
          {tr(
            "出口地址 {0} · {1} {2} · {3} · {4}",
            result.ip,
            result.country,
            result.city,
            result.isp,
            result.route,
          )}
          {result.preproxy ? tr("（已自动通过 {0} 连接）", result.preproxy) : ""}
        </small>
      )}
    </Field>
  );
}

type Props = {
  value: ProxyFieldsValue;
  onChange: (key: keyof ProxyFieldsValue, value: string) => void;
  // The password is already saved, so an empty field keeps it.
  hasPassword?: boolean;
  proxyId?: string;
  profileId?: string;
  savedProxyId?: string;
  onPreproxyFound?: (hop: Preproxy) => void;
  onLocated?: (hop: Preproxy) => void | Promise<void>;
  notify: (message: string) => void;
  notifyError: (error: Error) => void;
};

// The fields of a proxy: the address, the account, the password and the
// address where a new one is asked for. The environment and the library of
// proxies both use them, so a proxy is written the same way in both places.
export default function ProxyFields({
  value,
  onChange,
  hasPassword = false,
  proxyId = "",
  profileId = "",
  savedProxyId = "",
  onPreproxyFound,
  onLocated,
  notify,
  notifyError,
}: Props) {
  const [text, setText] = useState("");
  const [recognizing, setRecognizing] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [group] = useState(() => `proxy-ip-kind-${++formCount}`);

  const parts = splitServer(normalizeProxyServer(value.server));
  const [scheme, setScheme] = useState(parts.scheme);
  const [host, setHost] = useState(parts.host);
  const [port, setPort] = useState(parts.port);
  const [kind, setKind] = useState(kindOf(parts.host));
  // The address that was written last, so the fields are not taken back from
  // the form while the user is typing in them.
  const written = useRef("");

  useEffect(() => {
    if (value.server === written.current) return;
    const current = splitServer(normalizeProxyServer(value.server));
    setScheme(current.scheme);
    setHost(current.host);
    setPort(current.port);
    setKind(kindOf(current.host));
  }, [value.server]);

  const writeServer = (nextScheme: string, nextHost: string, nextPort: string) => {
    const address = normalizeProxyServer(buildServer(nextScheme, nextHost, nextPort));
    written.current = address;
    onChange("server", address);
  };

  const recognize = async () => {
    const pasted = text.trim();
    if (!pasted) {
      notifyError(new Error(tr("请先粘贴代理信息")));
      return;
    }
    setRecognizing(true);
    try {
      const parsed = await post("proxy-parse", { text: pasted });
      // The address is put together and read back, so a scheme that was
      // recognised in the spelling of curl is stored the way the kernel reads
      // it and the fields show what is stored.
      const address = normalizeProxyServer(
        buildServer(parsed.scheme || "http", parsed.host || "", String(parsed.port || "")),
      );
      const next = splitServer(address);
      setScheme(next.scheme);
      setHost(next.host);
      setPort(next.port);
      setKind(parsed.ip_version === "ipv6" ? "ipv6" : "ipv4");
      onChange("username", parsed.username || "");
      if (parsed.password) onChange("password", parsed.password);
      if (parsed.refresh_url) onChange("refresh_url", parsed.refresh_url);
      writeServer(next.scheme, next.host, next.port);
      notify(tr("已识别代理信息"));
    } catch (error) {
      notifyError(error as Error);
    } finally {
      setRecognizing(false);
    }
  };

  const refresh = async () => {
    setRefreshing(true);
    try {
      const answer = await post("proxy-refresh", {
        refresh_url: value.refresh_url || "",
        proxy_server: value.server,
        proxy_username: value.username,
        proxy_password: value.password || "",
        proxy_id: proxyId,
        profile_id: profileId,
        proxy_preproxy: value.preproxy || "",
        saved_proxy_id: savedProxyId,
      });
      setHost(answer.host || "");
      setPort(String(answer.port || ""));
      setKind(kindOf(answer.host));
      writeServer(scheme, answer.host || "", String(answer.port || ""));
      notify(tr("已获取新的代理地址：{0}", answer.host));
    } catch (error) {
      notifyError(error as Error);
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <>
      <Field label={tr("智能识别")}>
        <textarea
          placeholder={tr(
            "192.168.0.1:8000:代理 IP 用户名:代理 IP 密码[动态代理 IP 刷新 URL]",
          )}
          value={text}
          onChange={(event) => setText(event.target.value)}
          onBlur={() => {
            if (text.trim()) recognize();
          }}
        />
        <div className="geo-row">
          <button
            type="button"
            className="secondary"
            onClick={recognize}
            disabled={recognizing || !text.trim()}
          >
            {recognizing ? <LoaderCircle size={15} /> : <Zap size={15} />}
            {recognizing ? tr("正在识别…") : tr("识别")}
          </button>
          <small>{tr("把代理信息粘进来，地址、账号、密码和刷新地址都会填好。")}</small>
        </div>
      </Field>

      <div className="field">
        <span>{tr("代理 IP 类型")}</span>
        <div className="radio-row">
          <label>
            <input
              type="radio"
              name={group}
              checked={kind === "ipv4"}
              onChange={() => setKind("ipv4")}
            />
            <span>{tr("IPv4")}</span>
          </label>
          <label>
            <input
              type="radio"
              name={group}
              checked={kind === "ipv6"}
              onChange={() => setKind("ipv6")}
            />
            <span>{tr("IPv6")}</span>
          </label>
        </div>
      </div>

      <Field label={tr("代理 IP 信息")}>
        <div className="proxy-info">
          <select
            value={scheme}
            onChange={(event) => {
              const next = event.target.value;
              setScheme(next);
              writeServer(next, host, port);
            }}
          >
            {SCHEMES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
          <input
            placeholder={tr("代理 IP 主机")}
            value={host}
            onChange={(event) => {
              const next = event.target.value;
              setHost(next);
              setKind(kindOf(next));
              writeServer(scheme, next, port);
            }}
          />
          <input
            placeholder={tr("代理 IP 端口")}
            value={port}
            onChange={(event) => {
              const next = event.target.value;
              setPort(next);
              writeServer(scheme, host, next);
            }}
          />
        </div>
      </Field>

      <Field label={tr("代理 IP 用户名")}>
        <input
          autoComplete="off"
          placeholder={tr("请输入代理 IP 账号")}
          value={value.username || ""}
          onChange={(event) => onChange("username", event.target.value)}
        />
      </Field>

      <Field label={tr("代理 IP 密码")}>
        <input
          type="password"
          autoComplete="new-password"
          placeholder={hasPassword ? tr("已保存；留空不修改") : tr("请输入代理 IP 密码")}
          value={value.password ?? ""}
          onChange={(event) => onChange("password", event.target.value)}
        />
      </Field>

      <Field label={tr("刷新 URL")}>
        <div className="input-action">
          <input
            placeholder={tr("动态代理 IP 专用，静态代理 IP 无需填写")}
            value={value.refresh_url || ""}
            onChange={(event) => onChange("refresh_url", event.target.value)}
          />
          <button
            type="button"
            title={tr("获取新的代理地址")}
            onClick={refresh}
            disabled={refreshing || !(value.refresh_url || "").trim()}
          >
            {refreshing ? <LoaderCircle size={16} /> : <RefreshCw size={16} />}
          </button>
        </div>
        <small>{tr("填写后点右边的按钮，可以换一个新的代理地址。")}</small>
      </Field>

      <ProxyCheck
        value={value}
        proxyId={proxyId}
        profileId={profileId}
        savedProxyId={savedProxyId}
        onPreproxyFound={onPreproxyFound}
        onLocated={onLocated}
        notify={notify}
        notifyError={notifyError}
      />
    </>
  );
}
