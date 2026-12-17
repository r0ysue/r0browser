import React, { useEffect, useRef, useState } from "react";
import { t as tr } from "./i18n";
import Field from "./Field";
import ProxyFields, { ProxyCheck, ProxyFieldsValue, Preproxy } from "./ProxyFields";
import { normalizeProxyServer } from "./proxyScheme";

// The proxy of an environment. The panel works with these fields only, so it
// does not have to know the whole shape of an environment.
type ProxyConfig = {
  proxy_server: string;
  proxy_username: string;
  proxy_password?: string;
  has_password?: boolean;
  proxy_id?: string;
  proxy_preproxy?: string;
  proxy_preproxy_username?: string;
  proxy_preproxy_password?: string;
  proxy_preproxy_enabled?: boolean;
  proxy_refresh_url?: string;
};

// A proxy of the library. It can be picked instead of typing the address.
type SavedProxy = {
  id: string;
  name: string;
  server: string;
  username: string;
  has_password: boolean;
};

type Props = {
  config: ProxyConfig;
  proxies: SavedProxy[];
  profileId?: string;
  onChange: (key: string, value: string | boolean) => void;
  onPick: (id: string) => void;
  // Read the place of the exit address as soon as a check has answered.
  onLocated?: (hop: Preproxy) => void | Promise<void>;
  notify: (message: string) => void;
  notifyError: (error: Error) => void;
};

type Mode = "none" | "add" | "pick";

export default function ProxyIpPanel({
  config,
  proxies,
  profileId,
  onChange,
  onPick,
  onLocated,
  notify,
  notifyError,
}: Props) {
  // The mode the user picked. It cannot be worked out from the configuration
  // alone, because an environment without a proxy and an environment whose
  // proxy is being typed both look the same in the configuration. The mode the
  // configuration describes is only taken over when the configuration changes
  // from outside the panel, like when an environment is opened.
  const described: Mode = config.proxy_id ? "pick" : config.proxy_server ? "add" : "none";
  const [mode, setMode] = useState<Mode>(described);
  const describedRef = useRef(`${config.proxy_id}|${config.proxy_server}`);

  useEffect(() => {
    const identity = `${config.proxy_id}|${config.proxy_server}`;
    if (identity === describedRef.current) return;
    describedRef.current = identity;
    setMode(config.proxy_id ? "pick" : config.proxy_server ? "add" : "none");
  }, [config.proxy_id, config.proxy_server]);

  // The fields of the proxy, in the shape that the form of the library uses
  // as well, so both places work in the same way.
  const value: ProxyFieldsValue = {
    server: config.proxy_server || "",
    username: config.proxy_username || "",
    password: config.proxy_password ?? "",
    refresh_url: config.proxy_refresh_url || "",
    preproxy: config.proxy_preproxy || "",
    preproxy_username: config.proxy_preproxy_username || "",
    preproxy_password: config.proxy_preproxy_password || "",
  };

  const changeField = (key: keyof ProxyFieldsValue, next: string) => {
    if (key === "server") onChange("proxy_server", next);
    else if (key === "username") onChange("proxy_username", next);
    else if (key === "password") onChange("proxy_password", next);
    else if (key === "refresh_url") onChange("proxy_refresh_url", next);
  };

  const changeMode = (next: Mode) => {
    setMode(next);
    if (next === "none") {
      // The environment leaves the machine itself, so the proxy of the
      // environment is gone with it.
      onChange("proxy_id", "");
      onChange("proxy_server", "");
      onChange("proxy_username", "");
      onChange("proxy_password", "");
      return;
    }
    if (next === "pick") {
      // The proxy of the library brings its own credential with it.
      onPick(proxies[0]?.id || "");
      return;
    }
    onChange("proxy_id", "");
  };

  // The hop that carries the connection to the proxy is kept with the
  // environment, so the kernel reaches the proxy over the same way.
  const keepPreproxy = (hop: { server: string; username: string }) => {
    onChange("proxy_preproxy", hop.server);
    onChange("proxy_preproxy_username", hop.username);
    onChange("proxy_preproxy_enabled", true);
  };

  return (
    <div className="proxy-panel">
      <div className="proxy-mode">
        <button
          type="button"
          className={mode === "none" ? "active" : ""}
          onClick={() => changeMode("none")}
        >
          {tr("不使用")}
        </button>
        <button
          type="button"
          className={mode === "add" ? "active" : ""}
          onClick={() => changeMode("add")}
        >
          {tr("添加代理 IP")}
        </button>
        <button
          type="button"
          className={mode === "pick" ? "active" : ""}
          onClick={() => changeMode("pick")}
        >
          {tr("选择代理 IP")}
        </button>
      </div>

      {mode === "none" && (
        <div className="info-box">
          <p>{tr("这个环境不使用代理，直接使用本机网络。")}</p>
        </div>
      )}

      {mode === "pick" && (
        <>
          <Field label={tr("代理 IP")}>
            <select
              value={config.proxy_id || ""}
              onChange={(event) => onPick(event.target.value)}
            >
              <option value="">{tr("请选择代理 IP")}</option>
              {proxies.map((proxy) => (
                <option key={proxy.id} value={proxy.id}>
                  {proxy.name} · {normalizeProxyServer(proxy.server)}
                </option>
              ))}
            </select>
            <small>{tr("密码由管理器保管，不会显示在这里。")}</small>
          </Field>
          <ProxyCheck
            value={value}
            proxyId={config.proxy_id || ""}
            profileId={profileId || ""}
            onPreproxyFound={keepPreproxy}
            onLocated={onLocated}
            notify={notify}
            notifyError={notifyError}
          />
        </>
      )}

      {mode === "add" && (
        <ProxyFields
          value={value}
          onChange={changeField}
          hasPassword={!!config.has_password}
          profileId={profileId || ""}
          onPreproxyFound={keepPreproxy}
          onLocated={onLocated}
          notify={notify}
          notifyError={notifyError}
        />
      )}
    </div>
  );
}
