import CloudModeSwitcher from "./CloudModeSwitcher";
import { t as tr, useLanguage, dateLocale, LanguageSwitcher, initializeLanguage } from "./i18n";
import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Monitor,
  Network,
  Folder,
  ScrollText,
  Settings,
  Plus,
  Search,
  ChevronDown,
  ArrowUpRight,
  Play,
  Square,
  Copy,
  Pencil,
  Trash2,
  X,
  Check,
  Globe2,
  Fingerprint,
  ArrowRight,
  CircleHelp,
  RefreshCw,
  Layers,
  CheckCircle2,
  AlertCircle,
  LoaderCircle,
  Download,
  Upload,
  MoreHorizontal,
  Leaf,
  Bot,
  MapPin,
  Cookie,
  Bell,
} from "lucide-react";
import "./fonts.css";
import "./style.css";
import "./launch-options.css";
import "./authorization.css";
import "./billing-prompt.css";
import "./brand.css";
import CloudAccount from "./CloudAccount";
import BillingCenter from "./BillingCenter";
import LoginGate from "./LoginGate";
import McpPanel from "./McpPanel";
import TeamProfiles, { type Team } from "./TeamProfiles";
import TeamInvitations, { useTeamInvitations } from "./TeamInvitations";
import KernelManager from "./KernelManager";
import ClientUpdater, { ClientUpdateNotice } from "./ClientUpdater";
import ManagerShell from "./ManagerShell";
import ProxyIpPanel from "./ProxyIpPanel";
import ProxyFields, { Preproxy } from "./ProxyFields";
import { normalizeProxyServer } from "./proxyScheme";
import Field from "./Field";
type Config = {
  name: string;
  group: string;
  tags: string;
  note: string;
  fingerprint: string;
  fingerprint_template_id: string;
  fingerprint_generation_mode: string;
  platform: string;
  timezone: string;
  language: string;
  // Whether the language follows the country of the exit address. A site
  // compares the two, so an environment that leaves the country through a
  // proxy in Tokyo but answers in Chinese gives itself away.
  language_auto?: boolean;
  url: string;
  cdp_anti_detection: boolean;
  // The browser of an environment can run without a window. The switch
  // belongs to the environment, so an environment that was created before
  // the choice existed keeps its window.
  headless: boolean;
  proxy_server: string;
  proxy_username: string;
  proxy_password?: string;
  has_password?: boolean;
  // The proxy of the library that this environment points at. The credential
  // of that proxy stays on the machine of the manager.
  proxy_id?: string;
  // The hop that carries the connection to the proxy of the environment. The
  // kernel goes through it before it reaches the proxy, so the address the
  // world sees stays the one of the proxy of the environment.
  proxy_preproxy?: string;
  proxy_preproxy_username?: string;
  proxy_preproxy_password?: string;
  has_preproxy_password?: boolean;
  // Whether the environment uses a hop in front of its proxy. The hop is
  // optional, so the switch is off until it is asked for.
  proxy_preproxy_enabled?: boolean;
  // The address where the provider of a dynamic proxy hands out a new
  // address of it. It belongs to the environment, because the address of the
  // proxy changes with it.
  proxy_refresh_url?: string;
  kernel_version?: string;
  geo?: ProxyPlace;
  // The number that tells the workers of one machine apart. It is handed to
  // the kernel on its command line. The manager assigns it when the
  // environment is created, so the user does not fill it in.
  worker_id?: string | number;
  // What the browser answers when a site asks for the address over WebRTC.
  webrtc_mode?: string;
  // The cookies of the environment. They stay on the client, so the server
  // never sees them.
  cookie_text?: string;
};
// The position of the exit address of the proxy. It belongs to the
// environment, because that is the address the world sees.
type ProxyPlace = {
  latitude: number;
  longitude: number;
  accuracy?: number;
  timezone?: string;
  ip?: string;
  country?: string;
  country_code?: string;
  city?: string;
  isp?: string;
  // The language of the country of the exit address. It comes with the
  // position, so the browser answers the way a browser of that place does.
  language?: string;
};
type Profile = Config & {
  id: string;
  status: string;
  error: string;
  cdp: string;
  created: number;
  last_open: number;
};
type LaunchProfile = Pick<Profile, "id" | "name">;
type KernelReleaseCatalog = {
  releases: { version: string }[];
  available_versions: string[];
  release_error: string;
};
type KernelUpdateOffer = { asset_id: string; version: string; filename: string; kind?: "install" };
type KernelUpdatePrompt = { update: KernelUpdateOffer; targets: LaunchProfile[]; error?: string };
type KernelLaunchWait = { target: LaunchProfile; jobId?: string };
type StartResult = {
  kernel_update?: KernelUpdateOffer;
  kernel_update_started?: boolean;
  kernel_job_id?: string;
};
type Event = {
  id: number;
  time: number;
  name: string;
  action: string;
  detail: string;
};
// A proxy of the library. It can be picked again when an environment is
// created, so the connection does not have to be typed twice.
type SavedProxy = {
  id: string;
  name: string;
  server: string;
  username: string;
  has_password: boolean;
  // The hop that carries the connection to the proxy. It belongs to the proxy
  // of the library, so an environment that picks it uses the same chain.
  preproxy: string;
  preproxy_username: string;
  has_preproxy_password: boolean;
  // The address where the provider of a dynamic proxy hands out a new address
  // of it. It belongs to the proxy of the library, so every environment that
  // uses this proxy can ask for a new one.
  refresh_url: string;
  created: number;
  usage: number;
};
// A group of the list. It exists on its own, so it can be used before the
// first environment is put into it.
type SavedGroup = {
  id: string;
  name: string;
  created: number;
  usage: number;
};
type State = {
  profiles: Profile[];
  logs: Event[];
  kernel: string;
  kernel_available: boolean;
  data_dir: string;
  manager_version: string;
  proxies: SavedProxy[];
  groups: SavedGroup[];
  // How many environments this machine holds. The manager tells the client,
  // so the limit is the one of the service and not a number of the interface.
  max_environments?: number;
};
type FingerprintTemplate = { id: string; name: string; platform: string; fingerprint_config: any };
type FingerprintCapabilities = {
  sampled: boolean;
  generator_version: string;
  catalog_version: string;
};
const labels: Record<string, string> = {
  running: "运行中",
  stopped: "已停止",
  starting: "启动中",
  stopping: "关闭中",
  error: "异常",
};
// The shape the kernel reads the cookies of an environment from. The dialog
// shows it, so the user can write a cookie file that fits. A cookie needs a
// name and a value; the domain accepts a full address as well. A field that
// is left out stays out of the cookie, so the browser keeps its own default
// for it.
const COOKIE_FORMAT = `[
    {
        "name": "cookie1",
        "value": "1",
        "domain": "xxx.com",
        "path": "/",
        "session": false,
        "httpOnly": false,
        "secure": false,
        "sameSite": "None"
    },
    {
        "name": "cookie2",
        "value": "2",
        "domain": "xxx.com",
        "path": "/",
        "session": false,
        "httpOnly": false,
        "secure": false,
        "sameSite": "None"
    }
]

简写：只写名字和值就可以，域名可以写完整地址。

    [
        {
            "name": "CCC",
            "value": "3123123213",
            "domain": "https://baidu.com"
        }
    ]`;
const nav = [
  { name: "浏览器环境", icon: Monitor },
  { name: "团队环境", icon: Layers },
  { name: "代理管理", icon: Network },
  { name: "分组管理", icon: Folder },
  { name: "运行日志", icon: ScrollText },
  { name: "AI MCP", icon: Bot },
  { name: "费用中心", icon: Layers },
  { name: "设置", icon: Settings },
];
// The option of the group field that asks for a group of its own.
const NEW_GROUP = "__new_group__";
// The option of the proxy field that asks for a connection of its own.
const CUSTOM_PROXY = "__custom_proxy__";
const timezones = [
  "Asia/Shanghai",
  ...Intl.supportedValuesOf("timeZone").filter((value) => value !== "Asia/Shanghai"),
];
const BROWSER_PLATFORMS = ["windows", "macos", "linux", "android"];
// The templates name the two macOS kinds apart, but the browser is told the
// platform it presents itself as.
const browserPlatform = (platform?: string) => {
  const value = platform?.startsWith("macos") ? "macos" : platform || "windows";
  return BROWSER_PLATFORMS.includes(value) ? value : "windows";
};
// The template platform is shown with the same names the website uses, so a
// template is recognized across both.
const PLATFORM_LABELS: Record<string, string> = {
  windows: "Windows",
  macos: "macOS",
  "macos-intel": "macOS Intel",
  "macos-arm64": "macOS M 系列",
  linux: "Linux",
  android: "Android",
};
const platformLabel = (platform?: string) => PLATFORM_LABELS[platform || ""] || platform || "";
// The manager builds the fingerprint of an environment with the sampled
// generator, because it uses the weights of real devices. The stable
// generator stays the value of the environments that were created with it.
const FINGERPRINT_MODE_STABLE = "stable";
const FINGERPRINT_MODE_SAMPLED = "sampled-v1";
// A template belongs to the platform the browser presents itself as, so the
// two macOS templates both count as macOS.
const templatePlatform = (item: FingerprintTemplate) => browserPlatform(item.platform);
const templateMatchesPlatform = (item: FingerprintTemplate, platform: string) =>
  templatePlatform(item) === platform;
// The template a new environment starts from is the one of this machine.
const pickDefaultTemplate = (templates: FingerprintTemplate[], hostPlatform: string) => {
  if (!hostPlatform) return templates[0];
  return (
    templates.find((item) => item.platform === hostPlatform) ||
    templates.find((item) => templateMatchesPlatform(item, browserPlatform(hostPlatform))) ||
    templates[0]
  );
};
// A template keeps its configuration as an object or as a JSON string.
const templateConfig = (item: FingerprintTemplate) => {
  const value = item.fingerprint_config;
  if (typeof value !== "string") return value || {};
  try {
    return JSON.parse(value);
  } catch {
    return {};
  }
};
const fresh = (): Config => ({
  name: "",
  group: tr("未分组"),
  tags: "",
  note: "",
  fingerprint: crypto.randomUUID().replaceAll("-", ""),
  fingerprint_template_id: "",
  fingerprint_generation_mode: FINGERPRINT_MODE_SAMPLED,
  platform: "windows",
  timezone: "Asia/Shanghai",
  language: "zh-CN,zh,en-US,en",
  language_auto: true,
  url: "https://www.browserscan.net/",
  cdp_anti_detection: true,
  headless: false,
  proxy_server: "",
  proxy_username: "",
  proxy_password: "",
  proxy_id: "",
  proxy_preproxy: "",
  proxy_preproxy_username: "",
  proxy_preproxy_password: "",
  proxy_preproxy_enabled: false,
  worker_id: "",
  webrtc_mode: "proxy",
});
const active = (p: Profile) => ["running", "starting", "stopping"].includes(p.status);
const stamp = (n: number) =>
  n
    ? new Date(n * 1000).toLocaleString(dateLocale(), {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : tr("尚未启动");
const billingErrors = [
  "当前套餐不可用，请先充值或续费",
  "当前授权不允许启动新环境",
  "授权已到期或被撤销",
  "实例额度不足，请扩容或删除不需要的实例",
];
type ToastAction = "billing" | "kernels";
function collectKernelUpdate(
  prompts: KernelUpdatePrompt[],
  update: KernelUpdateOffer,
  target: LaunchProfile,
) {
  const group = prompts.find(
    (prompt) => prompt.update.asset_id === update.asset_id && prompt.update.kind === update.kind,
  );
  if (group) group.targets.push(target);
  else prompts.push({ update, targets: [target] });
}
function errorAction(text: string): ToastAction | undefined {
  if (billingErrors.some((message) => text.includes(message))) return "billing";
  if (
    ["管理器已开始自动下载", "请在内核页面手动重试", "请回到管理器的内核页面下载或修复"].some(
      (message) => text.includes(message),
    )
  )
    return "kernels";
  return undefined;
}
async function api(path: string, body?: unknown, headers?: Record<string, string>) {
  const response = await fetch(
    "/api/" + path,
    body === undefined
      ? { headers }
      : {
          method: "POST",
          headers: { ...headers, "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const data = await response.json();
  if (!response.ok) {
    // An error that the interface shows a dialog of its own for carries a
    // code, so it can be told apart from an ordinary failure.
    const error = new Error(data.error || "请求失败") as Error & { code?: string };
    error.code = data.code;
    throw error;
  }
  return data;
}
async function startProfile(
  id: string,
  options: { check_kernel_update?: true; kernel_update_asset_id?: string },
): Promise<StartResult> {
  return api(`profiles/${id}/start`, options);
}
function App({
  user,
  origin,
  onSessionChange,
  connectionNotice,
}: {
  user: {
    id: string;
    name: string;
    email: string;
  };
  origin: string;
  onSessionChange: () => void;
  connectionNotice: React.ReactNode;
}) {
  useLanguage();
  const [state, setState] = useState<State>({
    profiles: [],
    logs: [],
    kernel: "154.0.8033.0",
    kernel_available: false,
    data_dir: "",
    manager_version: "",
    proxies: [],
    groups: [],
    max_environments: 99,
  });
  const [fingerprintTemplates, setFingerprintTemplates] = useState<FingerprintTemplate[]>([]);
  const [hostPlatform, setHostPlatform] = useState("");
  // The system the manager runs on. The way the manager is opened again
  // differs between the systems, so the wording of the help follows it.
  const [hostOs, setHostOs] = useState("");
  const [fingerprintCapabilities, setFingerprintCapabilities] = useState<FingerprintCapabilities>({
    sampled: false,
    generator_version: "",
    catalog_version: "",
  });
  const [locating, setLocating] = useState(false);
  const [page, setPage] = useState("浏览器环境");
  const [teamWorkspace, setTeamWorkspace] = useState<{ enabled: boolean; teams: Team[] }>({
    enabled: false,
    teams: [],
  });
  const [teamWorkspaceRevision, setTeamWorkspaceRevision] = useState(0);
  const [inviteTeam, setInviteTeam] = useState("");
  const teamInboxEnabled = teamWorkspace.enabled && !!user.id && !!origin;
  const teamInvitations = useTeamInvitations(
    api,
    teamInboxEnabled,
    { id: user.id, origin },
    () => setTeamWorkspaceRevision((revision) => revision + 1),
  );
  const showMessages = teamInboxEnabled && teamInvitations.inbox?.enabled !== false;
  const pendingInvitations = teamInvitations.inbox?.invitations.length ?? 0;
  useEffect(() => {
    if (page === "消息通知" && !showMessages) setPage("个人中心");
  }, [page, showMessages]);
  function openMessages() {
    setPage("消息通知");
    void teamInvitations.refresh();
  }
  useEffect(() => {
    if (!user.id || !origin) return;
    let current = true;
    api("team-workspaces")
      .then((result) => {
        if (current) setTeamWorkspace(result);
      })
      .catch(() => {});
    return () => {
      current = false;
    };
  }, [teamWorkspaceRevision, user.email, user.id, origin]);
  const [focusKernelProgress, setFocusKernelProgress] = useState(false);
  const [launchKernelJobIds, setLaunchKernelJobIds] = useState<string[]>([]);
  const [focusClientUpdate, setFocusClientUpdate] = useState(false);
  const [search, setSearch] = useState("");
  const [group, setGroup] = useState("全部分组");
  const [status, setStatus] = useState("全部状态");
  const [selected, setSelected] = useState<string[]>([]);
  const [current, setCurrent] = useState(1);
  const [editor, setEditor] = useState<{
    config: Config;
    id?: string;
  } | null>(null);
  const [kernelCatalog, setKernelCatalog] = useState<{
    versions: string[];
    availableVersions?: Set<string>;
    failed: boolean;
  } | null>(null);
  const creatingProfile = editor !== null && !editor.id;
  const loadingKernels = creatingProfile && kernelCatalog === null;
  const selectedKernelVersion =
    editor?.config.kernel_version || (creatingProfile ? kernelCatalog?.versions[0] : undefined);
  const displayedKernelVersion = selectedKernelVersion || state.kernel;
  const kernelOptions = kernelCatalog?.versions.length
    ? kernelCatalog.versions
    : [displayedKernelVersion];
  const [tab, setTab] = useState("基本信息");
  const [toast, setToast] = useState<{
    text: string;
    bad?: boolean;
    action?: ToastAction;
    kind?: string;
    profileId?: string;
  } | null>(null);
  const [billingPrompt, setBillingPrompt] = useState<string | null>(null);
  const [kernelPrompts, setKernelPrompts] = useState<KernelUpdatePrompt[]>([]);
  const kernelPrompt = kernelPrompts[0];
  const kernelInstallPrompt = kernelPrompt?.update.kind === "install";
  const kernelDialog = useRef<HTMLDialogElement>(null);
  const continueWithKernelButton = useRef<HTMLButtonElement>(null);
  const [busy, setBusy] = useState(false);
  const [diagnosticBusy, setDiagnosticBusy] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [exitOpen, setExitOpen] = useState(false);
  const [exitError, setExitError] = useState("");
  const accountRef = useRef<HTMLDivElement>(null);
  const accountButton = useRef<HTMLButtonElement>(null);
  const exitDialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!accountOpen) return;
    const outside = (event: PointerEvent) => {
      if (!accountRef.current?.contains(event.target as Node)) setAccountOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setAccountOpen(false);
        accountButton.current?.focus();
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [accountOpen]);
  useEffect(() => {
    if (exitOpen) exitDialog.current?.showModal();
    else if (exitDialog.current?.open) exitDialog.current.close();
  }, [exitOpen]);
  useEffect(() => {
    const dialog = kernelDialog.current;
    if (!dialog) return;
    if (kernelPrompt) {
      if (!dialog.open) dialog.showModal();
      continueWithKernelButton.current?.focus();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [kernelPrompt]);
  async function signOut() {
    if (signingOut) return;
    setSigningOut(true);
    setExitError("");
    try {
      await api("cloud/logout", {});
      onSessionChange();
    } catch (error) {
      setExitError((error as Error).message);
    } finally {
      setSigningOut(false);
    }
  }
  const [connected, setConnected] = useState(false);
  const [confirm, setConfirm] = useState<Profile | null>(null);
  const [batchDelete, setBatchDelete] = useState(false);
  const [cookieFormat, setCookieFormat] = useState(false);
  const [help, setHelp] = useState(false);
  // The machine holds as many environments as it may. The dialog that says so
  // is shown when the user asks for one more.
  const [full, setFull] = useState(false);
  // How many environments this machine may hold. The service tells the
  // client, so the limit is the one of the service and not a number that
  // the interface made up.
  const environmentLimit = state.max_environments || 99;
  // The form of the proxy of the library. It is used to create a proxy and to
  // change one.
  const [proxyForm, setProxyForm] = useState<{
    id?: string;
    name: string;
    server: string;
    username: string;
    password: string;
    // The address where the provider of a dynamic proxy hands out a new
    // address of it. It belongs to the proxy, so it is saved with it.
    refresh_url: string;
    // The password is already saved, so an empty field keeps it.
    has_password?: boolean;
    preproxy: string;
    preproxy_username: string;
    preproxy_password: string;
    // The hop is optional, so the fields it needs are only shown once it is
    // asked for.
    preproxy_enabled: boolean;
  } | null>(null);
  // The form of a group. It is used to create a group and to rename one.
  const [groupForm, setGroupForm] = useState<{ id?: string; name: string } | null>(null);
  // The confirmation of an action that removes something.
  const [danger, setDanger] = useState<{
    title: string;
    description: string;
    action: () => Promise<void>;
  } | null>(null);
  // The name of a group that is written while the environment is created.
  const [groupDraft, setGroupDraft] = useState<string | null>(null);
  const importRef = useRef<HTMLInputElement>(null);
  const notify = (text: string, bad = false) =>
    setToast({ text, bad, action: bad ? errorAction(text) : undefined });
  const notifyError = (error: unknown) => {
    const text = error instanceof Error ? error.message : String(error);
    setToast({
      text: text === "当前授权不允许启动新环境" ? "当前套餐不可用，请先充值或续费。" : text,
      bad: true,
      action: errorAction(text),
    });
  };
  const uploadFullDiagnostic = async () => {
    if (diagnosticBusy) return;
    setDiagnosticBusy(true);
    try {
      const result = await api("diagnostics/full", {});
      notify(
        tr(
          "完整诊断已上传，诊断编号：{0}（{1} 个文件）",
          result.report_code || "",
          result.files?.length || 0,
        ),
      );
    } catch (error) {
      notifyError(error);
    } finally {
      setDiagnosticBusy(false);
    }
  };
  const openBilling = () => {
    setBillingPrompt(null);
    setEditor(null);
    setConfirm(null);
    setPage("费用中心");
    setToast(null);
  };
  const openKernelProgress = () => {
    setEditor(null);
    setConfirm(null);
    setPage("设置");
    setFocusKernelProgress(true);
    setToast(null);
  };
  function showKernelWait(waiting: KernelLaunchWait[], installing = true) {
    const ids = waiting.flatMap(({ jobId }) => (jobId ? [jobId] : []));
    if (ids.length) {
      setLaunchKernelJobIds((current) => [...new Set([...ids, ...current])]);
    }
    openKernelProgress();
    if (!installing) {
      setToast({
        text: "正在下载内核更新，完成后会自动打开环境",
        action: "kernels",
        kind: "kernel-update",
        profileId: waiting.length === 1 ? waiting[0].target.id : undefined,
      });
    }
  }
  async function refresh() {
    try {
      const next = await api("state");
      setState(next);
      setConnected(true);
      setToast((current) => {
        if (!current || current.kind !== "kernel-update" || !current.profileId) return current;
        const target = (next.profiles || []).find(
          (item: Profile) => item.id === current.profileId,
        );
        if (!target || target.status !== "running") return current;
        return { ...current, text: "内核更新已完成，浏览器已打开", kind: "kernel-update-done" };
      });
    } catch {
      setConnected(false);
    }
  }
  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 2000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!creatingProfile) return;
    let active = true;
    api("kernels")
      .then((catalog: KernelReleaseCatalog) => {
        if (!active) return;
        // The kernel API already orders the compatible releases by descending version.
        const versions = [...new Set(catalog.releases.map((release) => release.version))];
        setKernelCatalog({
          versions,
          availableVersions: new Set(catalog.available_versions),
          failed: Boolean(catalog.release_error),
        });
      })
      .catch(() => {
        if (active) setKernelCatalog({ versions: [], failed: true });
      });
    return () => {
      active = false;
    };
  }, [creatingProfile]);
  useEffect(() => {
    api("fingerprint-templates")
      .then((result) => {
        setFingerprintTemplates(result.items || []);
        // The template of this machine. A new environment starts from it.
        setHostPlatform(result.host_platform || "");
        // The system this manager runs on.
        setHostOs(result.host_os || "");
        // The sampled generator is only offered when the server announces
        // the capability. A server that stays silent keeps the stable one.
        const capabilities = result.capabilities || {};
        setFingerprintCapabilities({
          sampled: capabilities.sampled_fingerprint_generation === true,
          generator_version: capabilities.sampled_generator_version || "",
          catalog_version: capabilities.sampled_catalog_version || "",
        });
      })
      .catch(() => {
        setFingerprintTemplates([]);
        setFingerprintCapabilities({ sampled: false, generator_version: "", catalog_version: "" });
      });
  }, []);
  useEffect(() => {
    if (!toast) return;
    if (toast.action !== "kernels" || toast.kind === "kernel-update-done") {
      const timer = setTimeout(() => setToast(null), 4500);
      return () => clearTimeout(timer);
    }
  }, [toast]);
  useEffect(() => setCurrent(1), [search, group, status]);
  useEffect(() => {
    if (
      editor ||
      confirm ||
      help ||
      billingPrompt ||
      cookieFormat ||
      batchDelete ||
      proxyForm ||
      groupForm ||
      danger
    ) {
      const onKey = (e: KeyboardEvent) => {
        if (e.key === "Escape" && !busy) {
          if (billingPrompt) {
            setBillingPrompt(null);
            return;
          }
          if (cookieFormat) {
            setCookieFormat(false);
            return;
          }
          if (batchDelete) {
            setBatchDelete(false);
            return;
          }
          if (proxyForm) {
            setProxyForm(null);
            return;
          }
          if (groupForm) {
            setGroupForm(null);
            return;
          }
          if (danger) {
            setDanger(null);
            return;
          }
          setEditor(null);
          setConfirm(null);
          setHelp(false);
        }
      };
      window.addEventListener("keydown", onKey);
      return () => window.removeEventListener("keydown", onKey);
    }
  }, [
    editor,
    confirm,
    help,
    billingPrompt,
    cookieFormat,
    batchDelete,
    proxyForm,
    groupForm,
    danger,
    busy,
  ]);
  const profiles = state.profiles;
  // The groups of the list and the groups that the environments use are one
  // list, so a group that was written by hand is not lost.
  const groups = [
    ...new Set([...state.groups.map((g) => g.name), ...profiles.map((p) => p.group)]),
  ]
    .filter(Boolean)
    .sort();
  // The groups of the list and the groups that only the environments know are
  // one list for the page of the groups.
  const groupRows: SavedGroup[] = [
    ...state.groups,
    ...[...new Set(profiles.map((p) => p.group))]
      .filter((name) => name && !state.groups.some((g) => g.name === name))
      .map((name) => ({
        id: "",
        name,
        created: 0,
        usage: profiles.filter((p) => p.group === name).length,
      })),
  ].sort((a, b) => a.name.localeCompare(b.name));
  const filtered = profiles.filter(
    (p) =>
      (group === "全部分组" || p.group === group) &&
      (status === "全部状态" || p.status === status) &&
      [p.name, p.group, p.tags, p.note, p.proxy_server, p.id]
        .join(" ")
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  const pages = Math.max(1, Math.ceil(filtered.length / 10));
  const actualPage = Math.min(current, pages);
  const visible = filtered.slice((actualPage - 1) * 10, actualPage * 10);
  const countRunning = profiles.filter((p) => p.status === "running").length;
  const selectedProfiles = profiles.filter((p) => selected.includes(p.id));
  async function operate(p: Profile, op: string) {
    setBusy(true);
    try {
      if (op === "start") {
        const result = await startProfile(p.id, { check_kernel_update: true });
        if (result.kernel_update) {
          setToast(null);
          setKernelPrompts([{ update: result.kernel_update, targets: [p] }]);
          return;
        }
        if (result.kernel_update_started) {
          showKernelWait([{ target: p, jobId: result.kernel_job_id }]);
          return;
        }
      } else {
        await api(`profiles/${p.id}/${op}`, {});
      }
      await refresh();
      notify(
        op === "prioritize"
          ? "已设为优先使用"
          : op === "copy"
            ? "已复制配置，新环境使用独立指纹与空白数据"
            : op === "delete"
              ? "环境已删除，磁盘数据已保留"
              : op === "start"
                ? "正在启动浏览器"
                : "正在关闭并保存会话",
      );
      setConfirm(null);
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
    }
  }
  async function batch(op: string) {
    setBusy(true);
    let success = 0;
    const failures: string[] = [];
    const prompts: KernelUpdatePrompt[] = [];
    const waiting: KernelLaunchWait[] = [];
    for (const p of selectedProfiles) {
      try {
        if (op === "start") {
          const result = await startProfile(p.id, { check_kernel_update: true });
          if (result.kernel_update) {
            collectKernelUpdate(prompts, result.kernel_update, p);
            continue;
          }
          if (result.kernel_update_started) {
            waiting.push({ target: p, jobId: result.kernel_job_id });
            continue;
          }
        } else {
          await api(`profiles/${p.id}/${op}`, {});
        }
        success++;
      } catch (e) {
        failures.push(`${p.name}：${(e as Error).message}`);
      }
    }
    await refresh();
    setBusy(false);
    if (prompts.length) setKernelPrompts(prompts);
    if (waiting.length) showKernelWait(waiting);
    else if (prompts.length) setToast(null);
    if ((waiting.length || prompts.length) && !success && !failures.length) return;
    if (failures.some((message) => billingErrors.some((error) => message.includes(error))))
      notifyError(
        new Error(
          failures.find((message) => billingErrors.some((error) => message.includes(error)))!,
        ),
      );
    else
      notify(
        failures.length
          ? tr("{0} 个成功；{1}", success, failures.join("；"))
          : tr("已提交 {0} 个环境的{1}操作", success, tr(op === "start" ? "启动" : "关闭")),
        !!failures.length,
      );
  }
  async function chooseKernelUpdate(install: boolean) {
    if (!kernelPrompt || busy) return;
    if (!install && kernelInstallPrompt) {
      setKernelPrompts((current) => current.slice(1));
      return;
    }
    setBusy(true);
    const prompts: KernelUpdatePrompt[] = [];
    const failures: string[] = [];
    const failedTargets: LaunchProfile[] = [];
    const waiting: KernelLaunchWait[] = [];
    let started = 0;
    try {
      const options = install ? { kernel_update_asset_id: kernelPrompt.update.asset_id } : {};
      for (const target of kernelPrompt.targets) {
        try {
          const result = await startProfile(target.id, options);
          if (result.kernel_update) collectKernelUpdate(prompts, result.kernel_update, target);
          else if (result.kernel_update_started)
            waiting.push({ target, jobId: result.kernel_job_id });
          else started++;
        } catch (error) {
          const text = error instanceof Error ? error.message : String(error);
          failures.push(kernelPrompt.targets.length === 1 ? text : `${target.name}：${text}`);
          failedTargets.push(target);
        }
      }
      if (install && failedTargets.length) {
        prompts.unshift({
          update: kernelPrompt.update,
          targets: failedTargets,
          error: failures.join("；"),
        });
      }
      setKernelPrompts((current) => [...prompts, ...current.slice(1)]);
      if (failures.length && !install) {
        notifyError(new Error(failures.join("；")));
      } else if (waiting.length) {
        showKernelWait(waiting, kernelInstallPrompt);
      } else if (started) {
        notify(
          started === 1
            ? "正在启动浏览器"
            : tr("已提交 {0} 个环境的{1}操作", started, tr("启动")),
        );
      }
      await refresh();
    } finally {
      setBusy(false);
    }
  }
  async function batchDeleteProfiles() {
    // Every environment is deleted on its own, so one environment that is
    // still running does not stop the others.
    setBusy(true);
    let success = 0;
    const failures: string[] = [];
    for (const p of selectedProfiles) {
      try {
        await api(`profiles/${p.id}/delete`, {});
        success++;
      } catch (e) {
        failures.push(`${p.name}：${(e as Error).message}`);
      }
    }
    setSelected([]);
    setBatchDelete(false);
    await refresh();
    setBusy(false);
    notify(
      failures.length
        ? tr("{0} 个成功；{1}", success, failures.join("；"))
        : tr("已删除 {0} 个环境，磁盘数据已保留", success),
      !!failures.length,
    );
  }
  function edit(p?: Profile) {
    if (!p && state.profiles.length >= environmentLimit) {
      // The machine holds as many environments as it may. The number of a
      // deleted environment is given to the next one, so deleting one makes
      // room again.
      setFull(true);
      return;
    }
    const config = p ? { ...p, proxy_password: undefined } : fresh();
    // The address is kept in one spelling, so the form and the summary of the
    // environment show what the kernel is given.
    if (config.proxy_server) config.proxy_server = normalizeProxyServer(config.proxy_server);
    if (config.proxy_preproxy) config.proxy_preproxy = normalizeProxyServer(config.proxy_preproxy);
    // A new environment is built with the sampled generator. An environment
    // that was created before it existed keeps the one it was created with.
    config.fingerprint_generation_mode =
      config.fingerprint_generation_mode || FINGERPRINT_MODE_SAMPLED;
    if (!p) {
      setKernelCatalog(null);
      // A new environment starts from the template of this machine, so the
      // template and the platform of the environment always agree.
      const template = pickDefaultTemplate(fingerprintTemplates, hostPlatform);
      if (template) {
        const value = templateConfig(template);
        config.fingerprint_template_id = template.id;
        config.platform = browserPlatform(value?.platform || template.platform);
        config.timezone = value?.timezone?.value || config.timezone;
        config.language = Array.isArray(value?.languages?.value)
          ? value.languages.value.join(",")
          : config.language;
      }
    }
    setEditor(p ? { id: p.id, config } : { config });
    setTab("基本信息");
  }
  async function save(e?: React.FormEvent, openAfter = false) {
    e?.preventDefault();
    if (!editor || loadingKernels) return;
    setBusy(true);
    try {
      const body: Partial<Config> = { ...editor.config };
      if (!editor.id && selectedKernelVersion) body.kernel_version = selectedKernelVersion;
      // The address is stored the way the kernel reads it.
      if (body.proxy_server) body.proxy_server = normalizeProxyServer(body.proxy_server);
      if (body.proxy_preproxy) body.proxy_preproxy = normalizeProxyServer(body.proxy_preproxy);
      if (body.language_auto !== false) {
        // The language follows the country of the exit address, so the
        // language of the form is not sent along: a language that is sent
        // is a language the user chose.
        delete body.language;
      }
      const created = await api(
        editor.id ? `profiles/${editor.id}/edit` : "profiles",
        body,
      );
      // The profile is already saved, even if starting it must wait for a kernel download.
      setEditor(null);
      await refresh();
      if (!editor.id && openAfter && created.id) {
        const target = { id: created.id, name: created.name || editor.config.name };
        const result = await startProfile(target.id, { check_kernel_update: true });
        if (result.kernel_update) {
          setToast(null);
          setKernelPrompts([{ update: result.kernel_update, targets: [target] }]);
          return;
        }
        if (result.kernel_update_started) {
          showKernelWait([{ target, jobId: result.kernel_job_id }]);
          return;
        }
        await refresh();
      }
      const place = created?.geo as ProxyPlace | undefined;
      const geoError = String(created?.geo_error || "");
      if (geoError) {
        // The position of the proxy is read again when the environment is
        // saved. A service that does not answer leaves the stored position
        // alone, so the save still succeeds.
        notify(tr("环境配置已保存，但未能按代理获取位置：{0}", geoError), true);
      } else if (place && place.latitude !== undefined) {
        notify(
          tr(
            "环境配置已保存，已按代理获取时区与经纬度：{0}",
            [place.city, place.country].filter(Boolean).join(" · ") || place.ip || "",
          ),
        );
      } else {
        notify(openAfter ? "环境已创建，正在启动浏览器" : "环境配置已保存");
      }
    } catch (e) {
      const text = e instanceof Error ? e.message : String(e);
      const code = e instanceof Error ? (e as { code?: string }).code : "";
      if (code === "environments_full" || text.includes("环境已满")) {
        // The machine is full. The dialog says so instead of a short hint.
        setEditor(null);
        setFull(true);
      } else if (!editor.id && errorAction(text) === "billing") {
        setToast(null);
        setBillingPrompt(text);
      } else {
        notifyError(e);
      }
    } finally {
      setBusy(false);
    }
  }
  function change(key: keyof Config, value: string | boolean) {
    setEditor((prev) => (prev ? { ...prev, config: { ...prev.config, [key]: value } } : null));
  }
  // The proxy of the library that the environment points at. The credential
  // stays on the machine of the manager, so the form never shows it.
  function pickProxy(id: string) {
    setEditor((prev) => {
      if (!prev) return prev;
      if (!id) {
        // A connection of its own, so the fields become editable again.
        return { ...prev, config: { ...prev.config, proxy_id: "" } };
      }
      const proxy = state.proxies.find((item) => item.id === id);
      if (!proxy) return prev;
      return {
        ...prev,
        config: {
          ...prev.config,
          proxy_id: proxy.id,
          proxy_server: normalizeProxyServer(proxy.server),
          proxy_username: proxy.username,
          proxy_password: "",
          // The proxy of the library carries its own hop, so the environment
          // shows the same chain. The credential of the hop stays on the
          // machine of the manager, so it is not carried here.
          proxy_preproxy: normalizeProxyServer(proxy.preproxy ?? ""),
          proxy_preproxy_username: proxy.preproxy_username ?? "",
          proxy_preproxy_password: "",
          // The library brings its own hop, so the switch follows it.
          proxy_preproxy_enabled: !!proxy.preproxy,
          // The address where the provider of a dynamic proxy hands out a new
          // address of it belongs to the proxy, so the environment uses the
          // same one.
          proxy_refresh_url: proxy.refresh_url ?? "",
        },
      };
    });
  }
  function pickGroup(name: string) {
    if (name === NEW_GROUP) {
      setGroupDraft("");
      return;
    }
    change("group", name);
  }
  async function saveProxy() {
    if (!proxyForm) return;
    setBusy(true);
    try {
      const body = {
        name: proxyForm.name,
        server: normalizeProxyServer(proxyForm.server),
        username: proxyForm.username,
        password: proxyForm.password,
        refresh_url: proxyForm.refresh_url,
        preproxy: normalizeProxyServer(proxyForm.preproxy),
        preproxy_username: proxyForm.preproxy_username,
        preproxy_password: proxyForm.preproxy_password,
      };
      if (proxyForm.id) {
        await api(`proxies/${proxyForm.id}/update`, body);
        notify(tr("代理已保存"));
      } else {
        await api("proxies", body);
        notify(tr("代理已创建"));
      }
      setProxyForm(null);
      await refresh();
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
    }
  }
  async function saveGroup() {
    if (!groupForm) return;
    setBusy(true);
    try {
      if (groupForm.id) {
        await api(`groups/${groupForm.id}/update`, { name: groupForm.name });
        notify(tr("分组已重命名"));
      } else {
        await api("groups", { name: groupForm.name });
        notify(tr("分组已创建"));
      }
      setGroupForm(null);
      await refresh();
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
    }
  }
  function removeProxy(proxy: SavedProxy) {
    setDanger({
      title: tr("删除代理「{0}」？", proxy.name),
      description: tr("只删除代理库里的这一条。已经创建的环境保留自己的连接，不受影响。"),
      action: async () => {
        await api(`proxies/${proxy.id}/delete`, {});
        notify(tr("代理已删除"));
        await refresh();
      },
    });
  }
  function removeAllProxies() {
    const count = state.proxies.length;
    setDanger({
      title: tr("删除代理库里的全部代理？"),
      description: tr(
        "会删掉代理库里的 {0} 条代理。已经创建的环境保留自己的连接，不受影响。",
        count,
      ),
      action: async () => {
        await api("proxies/delete-all", {});
        notify(tr("代理库已清空"));
        await refresh();
      },
    });
  }
  function removeGroup(group: SavedGroup) {
    setDanger({
      title: tr("删除分组「{0}」？", group.name),
      description: tr("只删除分组列表里的这一条。分组里的环境不会被删除，需要先把这些环境移到其它分组。"),
      action: async () => {
        await api(`groups/${group.id}/delete`, {});
        notify(tr("分组已删除"));
        await refresh();
      },
    });
  }
  async function runDanger() {
    if (!danger) return;
    setBusy(true);
    try {
      await danger.action();
      setDanger(null);
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
    }
  }
  function selectFingerprintTemplate(id: string) {
    const template = fingerprintTemplates.find((item) => item.id === id);
    if (!template) return;
    const value = templateConfig(template);
    setEditor((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        config: {
          ...prev.config,
          fingerprint_template_id: id,
          platform: browserPlatform(value?.platform || template.platform),
          timezone: value?.timezone?.value || prev.config.timezone,
          language: Array.isArray(value?.languages?.value)
            ? value.languages.value.join(",")
            : prev.config.language,
        },
      };
    });
  }
  function selectPlatform(platform: string) {
    setEditor((prev) => {
      if (!prev) return prev;
      // The platform is the driver of a new environment, so the template
      // follows it. An environment that keeps a template keeps its platform
      // as well, because the stored fingerprint belongs to that template.
      const current = fingerprintTemplates.find(
        (item) => item.id === prev.config.fingerprint_template_id,
      );
      const target =
        current && templateMatchesPlatform(current, platform)
          ? current
          : fingerprintTemplates.find((item) => templateMatchesPlatform(item, platform));
      const config = { ...prev.config, platform };
      if (target) {
        const value = templateConfig(target);
        config.fingerprint_template_id = target.id;
        config.timezone = value?.timezone?.value || config.timezone;
        config.language = Array.isArray(value?.languages?.value)
          ? value.languages.value.join(",")
          : config.language;
      }
      return { ...prev, config };
    });
  }
  async function locateProxy(hop?: Preproxy) {
    // The lookup travels through the proxy itself, so the position belongs
    // to the environment and not to this computer. A check that has just
    // answered passes the hop it found, because the form has not taken that
    // hop over yet.
    const current = editor?.config;
    if (!current?.proxy_server) {
      notifyError(new Error(tr("请先填写代理地址")));
      return;
    }
    setLocating(true);
    try {
      const place = (await api("proxy-locate", {
        // The environment that is edited keeps its credential on this
        // machine, so the lookup may use the saved one.
        profile_id: editor?.id ?? "",
        // A proxy of the library carries its own chain, so the lookup uses
        // the whole of it, including the credentials that never travel here.
        proxy_id: current.proxy_id ?? "",
        proxy_server: current.proxy_server,
        proxy_username: current.proxy_username,
        proxy_password: current.proxy_password ?? "",
        proxy_preproxy: hop?.server || current.proxy_preproxy || "",
        proxy_preproxy_username: hop?.username || current.proxy_preproxy_username || "",
        proxy_preproxy_password: hop?.password || current.proxy_preproxy_password || "",
      })) as ProxyPlace;
      setEditor((prev) =>
        prev
          ? {
              ...prev,
              config: {
                ...prev.config,
                timezone: place.timezone || prev.config.timezone,
                // The language follows the country of the exit address, so
                // the form shows it as soon as the position is known.
                language:
                  prev.config.language_auto === false
                    ? prev.config.language
                    : place.language || prev.config.language,
                geo: place,
              },
            }
          : null,
      );
      notify(tr("已按代理获取：{0}（{1}）", place.timezone || tr("未知时区"), place.ip || ""));
    } catch (e) {
      notifyError(e);
    } finally {
      setLocating(false);
    }
  }
  async function exportConfig() {
    // The file is written by the manager service. A download started by the
    // page cannot be saved by the web view of the macOS client, and the
    // service writes the same file on every platform.
    setBusy(true);
    try {
      const ids = selectedProfiles.length
        ? selectedProfiles.map((p) => p.id)
        : [];
      const answer = await api("profiles/export", { ids });
      notify(tr("配置已导出到 {0}（不含密码与浏览器会话）", answer.path));
    } catch (e) {
      notifyError(e as Error);
    } finally {
      setBusy(false);
    }
  }
  async function importConfig(file?: File) {
    if (!file) return;
    setBusy(true);
    try {
      if (file.size > 1000000) throw new Error("导入文件不能超过 1 MB");
      const items = JSON.parse(await file.text());
      if (!Array.isArray(items) || items.length > 100)
        throw new Error("请选择最多包含 100 个环境的 JSON 数组");
      let count = 0;
      const errors: string[] = [];
      for (const item of items) {
        try {
          // A bulk import does not ask for the position of every proxy, so
          // the file is imported without waiting for the services of the
          // internet. The position is read when the environment opens.
          await api("profiles", { ...item, auto_geo: false });
          count++;
        } catch (e) {
          errors.push((e as Error).message);
        }
      }
      await refresh();
      if (errors.some((message) => billingErrors.some((error) => message.includes(error))))
        notifyError(
          new Error(
            errors.find((message) => billingErrors.some((error) => message.includes(error)))!,
          ),
        );
      else
        notify(
          tr(
            "已导入 {0} 个环境{1}",
            count,
            errors.length ? tr("，{0} 个失败：{1}", errors.length, errors[0]) : "",
          ),
          !!errors.length,
        );
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
      if (importRef.current) importRef.current.value = "";
    }
  }
  const toggle = (id: string) =>
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  const config = editor?.config;
  // A new environment offers the templates of the chosen platform, so the
  // template and the platform of the environment can never disagree. An
  // existing environment keeps the template of its stored snapshot, so its
  // whole list stays visible.
  const platformTemplates = fingerprintTemplates.filter((item) =>
    templateMatchesPlatform(item, config?.platform || "windows"),
  );
  // Every template of the platform of the environment can be used. The
  // sampled generator builds the desktop ones, and the other platforms keep
  // the snapshot of their own template.
  const templateOptions =
    editor?.id || !platformTemplates.length ? fingerprintTemplates : platformTemplates;
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <img src="/favicon.svg" />
          <div>
            R0Browser<span>MANAGER</span>
          </div>
        </div>

        <div className="workspace">
          <div className="workspace-icon">
            <Layers size={18} />
          </div>
          <div>
            {tr("本地工作空间")}
            <small>LOCAL WORKSPACE</small>
          </div>
          <span className="workspace-dot" />
        </div>

        <div className="nav-caption">{tr("工作空间")}</div>
        <nav>
          {nav.filter(({ name }) => name !== "团队环境" || teamWorkspace.enabled).map(({ name, icon: Icon }) => (
            <button
              key={name}
              className={page === name ? "nav-item chosen" : "nav-item"}
              onClick={() => setPage(name)}
            >
              <Icon size={19} />
              {tr(name)}
              {name === "浏览器环境" && <span className="nav-count">{profiles.length}</span>}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="engine-card">
            <span className="engine-icon">
              <Leaf size={20} />
            </span>
            <strong>{tr("为每一个环境，保留独立身份")}</strong>
            <p>{tr("本地存储 · 独立会话 · 稳定指纹")}</p>
            <div>
              <i />
              R0Browser Engine <span>{state.kernel.split(".")[0]}</span>
            </div>
          </div>
          <button className="help" onClick={() => setHelp(true)}>
            <CircleHelp size={18} />
            {tr("使用说明")}
            <ArrowUpRight size={15} />
          </button>
          <div className="user">
            <span>L</span>
            <div>
              {user.name}
              <small>{user.email}</small>
            </div>
            <span className="local-label">LOCAL</span>
          </div>
        </div>
      </aside>

      <main>
        <header className="topbar">
          <div>
            {tr(page === "消息通知" ? "个人中心" : "工作空间")}
            <span>/</span> <strong>{tr(page)}</strong>
          </div>
          <div className="top-right">
            <ClientUpdateNotice
              onOpen={() => {
                setPage("设置");
                setFocusClientUpdate(true);
              }}
            />
            <CloudModeSwitcher />
            <LanguageSwitcher />
            <span className={`connection ${connected ? "" : "offline"}`}>
              <i />
              {connected ? tr("本地服务已连接") : tr("正在连接本地服务")}
            </span>
            <span className="divider" />
            <div className="account-dropdown" ref={accountRef}>
              <button
                className="account-trigger"
                ref={accountButton}
                aria-label={
                  showMessages && pendingInvitations
                    ? tr("用户菜单，{0} 条待处理消息", pendingInvitations)
                    : tr("用户菜单")
                }
                aria-expanded={accountOpen}
                aria-controls="account-dropdown-panel"
                onClick={() => setAccountOpen(!accountOpen)}
              >
                <span className="account-avatar">
                  {(user.name || user.email).slice(0, 1).toUpperCase()}
                </span>
                <span className="account-user-name">{user.name || user.email}</span>
                {showMessages && pendingInvitations > 0 && (
                  <span className="team-inbox__count" aria-hidden="true">{pendingInvitations}</span>
                )}
                <ChevronDown size={15} />
              </button>
              {accountOpen && (
                <div className="account-dropdown-panel" id="account-dropdown-panel">
                  <div className="account-menu-identity">
                    <strong>{user.name}</strong>
                    <small>{user.email}</small>
                  </div>
                  <button
                    onClick={() => {
                      setPage("个人中心");
                      setAccountOpen(false);
                      accountButton.current?.focus();
                    }}
                  >
                    <Globe2 size={16} />
                    {tr("个人中心")}
                  </button>
                  {showMessages && (
                    <button
                      onClick={() => {
                        openMessages();
                        setAccountOpen(false);
                        accountButton.current?.focus();
                      }}
                    >
                      <Bell size={16} aria-hidden="true" />
                      {tr("消息通知")}
                      {pendingInvitations > 0 && (
                        <span className="team-inbox__count">{pendingInvitations}</span>
                      )}
                    </button>
                  )}
                  <button
                    onClick={() => {
                      setAccountOpen(false);
                      setExitError("");
                      setExitOpen(true);
                    }}
                  >
                    {tr("退出登录")}
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <div className="content">
          {connectionNotice}
          <div className="heading">
            <div>
              {page !== "团队环境" && page !== "消息通知" && (
                <div className="eyebrow">YOUR BROWSERS, IN ONE PLACE</div>
              )}
              <h1>
                {tr(page)}
                <span className="heading-dot">.</span>
              </h1>
              {page !== "团队环境" && page !== "消息通知" && (
                <p>
                  {page === "浏览器环境"
                    ? tr("让每个工作环境独立、有序，随时准备就绪。")
                    : page === "代理管理"
                      ? tr("查看环境使用的代理连接，集中维护网络配置。")
                      : page === "分组管理"
                        ? tr("按用途组织环境，让日常切换更轻松。")
                        : page === "运行日志"
                          ? tr("查看环境的创建、启动、关闭与异常记录。")
                          : page === "AI MCP"
                            ? tr("让 AI 安全调用本机浏览器环境与页面操作。")
                            : tr("本地运行，数据由你掌握。")}
                </p>
              )}
            </div>
            {page === "浏览器环境" && (
              <button className="primary" onClick={() => edit()}>
                <Plus size={18} />
                {tr("新建环境")}
              </button>
            )}
            {page === "代理管理" && (
              <button
                className="primary"
                onClick={() =>
                  setProxyForm({
                    name: "",
                    server: "",
                    username: "",
                    password: "",
                    refresh_url: "",
                    preproxy: "",
                    preproxy_username: "",
                    preproxy_password: "",
                    preproxy_enabled: false,
                  })
                }
              >
                <Plus size={18} />
                {tr("新建代理")}
              </button>
            )}
            {page === "分组管理" && (
              <button className="primary" onClick={() => setGroupForm({ name: "" })}>
                <Plus size={18} />
                {tr("创建分组")}
              </button>
            )}
            {page === "个人中心" && showMessages && (
              <button className="secondary" type="button" onClick={openMessages}>
                <Bell size={16} aria-hidden="true" /> {tr("消息通知")}
                {pendingInvitations > 0 && (
                  <span className="team-inbox__count">{pendingInvitations}</span>
                )}
              </button>
            )}
          </div>

          {page === "浏览器环境" && (
            <>
              <div className="stats">
                <Stat
                  label={tr("全部环境")}
                  value={profiles.length}
                  hint={tr("独立的浏览器工作环境")}
                  icon={<Monitor />}
                />
                <Stat
                  label={tr("正在运行")}
                  value={countRunning}
                  hint={tr("浏览器会话已就绪")}
                  icon={<Play />}
                  green
                />
                <Stat
                  label={tr("环境分组")}
                  value={groups.length}
                  hint={tr("按工作用途灵活整理")}
                  icon={<Folder />}
                />
                <Stat
                  label={tr("已配置代理")}
                  value={profiles.filter((p) => p.proxy_server).length}
                  hint={tr("为环境指定网络连接")}
                  icon={<Network />}
                />
              </div>

              <section className="panel">
                <div className="panel-heading">
                  <div>
                    <h2>
                      {tr("环境列表")}
                      <span>{profiles.length}</span>
                    </h2>
                    <p>
                      {tr("当前默认内核")} · {connected ? `Chromium ${state.kernel}` : tr("正在读取…")}
                      {connected && !state.kernel_available && ` · ${tr("未找到")}`}
                    </p>
                  </div>
                  <div className="actions">
                    <input
                      ref={importRef}
                      hidden
                      type="file"
                      accept=".json"
                      onChange={(e) => importConfig(e.target.files?.[0])}
                    />
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => importRef.current?.click()}
                    >
                      <Upload size={15} />
                      {tr("导入")}
                    </button>
                    <button
                      className="secondary"
                      onClick={exportConfig}
                      disabled={!profiles.length}
                    >
                      <Download size={15} />
                      {tr("导出")}
                    </button>
                    <button className="icon-button" title={tr("刷新列表")} onClick={refresh}>
                      <RefreshCw size={16} />
                    </button>
                  </div>
                </div>

                <div className="filters">
                  <label className="search">
                    <Search size={17} />
                    <input
                      placeholder={tr("搜索环境名称、标签或代理…")}
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                    />
                    {search && (
                      <button onClick={() => setSearch("")} aria-label={tr("清除搜索")}>
                        <X size={14} />
                      </button>
                    )}
                  </label>
                  <div className="select-wrap">
                    <Folder size={15} />
                    <select
                      aria-label={tr("按分组筛选")}
                      value={group}
                      onChange={(e) => setGroup(e.target.value)}
                    >
                      <option value="全部分组">{tr("全部分组")}</option>
                      {groups.map((g) => (
                        <option key={g}>{g}</option>
                      ))}
                    </select>
                    <ChevronDown size={14} />
                  </div>
                  <div className="select-wrap">
                    <span className="tiny-dot" />
                    <select
                      aria-label={tr("按状态筛选")}
                      value={status}
                      onChange={(e) => setStatus(e.target.value)}
                    >
                      <option value="全部状态">{tr("全部状态")}</option>
                      {Object.entries(labels).map(([key, label]) => (
                        <option key={key} value={key}>
                          {tr(label)}
                        </option>
                      ))}
                    </select>
                    <ChevronDown size={14} />
                  </div>
                  {(search || group !== "全部分组" || status !== "全部状态") && (
                    <button
                      className="text-button"
                      onClick={() => {
                        setSearch("");
                        setGroup("全部分组");
                        setStatus("全部状态");
                      }}
                    >
                      {tr("重置")}
                    </button>
                  )}
                  <span className="filter-note">
                    {tr("共")}
                    {filtered.length}
                    {tr("个环境")}
                  </span>
                </div>

                {selectedProfiles.length > 0 && (
                  <div className="selection">
                    <CheckCircle2 size={16} />
                    {tr("已选择")}
                    {selectedProfiles.length}
                    {tr("个环境")}
                    <button disabled={busy} onClick={() => batch("start")}>
                      <Play size={13} />
                      {tr("批量启动")}
                    </button>
                    <button disabled={busy} onClick={() => batch("stop")}>
                      <Square size={13} />
                      {tr("批量关闭")}
                    </button>
                    <button
                      className="selection-danger"
                      disabled={busy}
                      onClick={() => setBatchDelete(true)}
                    >
                      <Trash2 size={13} />
                      {tr("批量删除")}
                    </button>
                    <button className="selection-clear" onClick={() => setSelected([])}>
                      {tr("取消选择")}
                    </button>
                  </div>
                )}

                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th className="check-cell">
                          <input
                            type="checkbox"
                            aria-label={tr("选择本页全部环境")}
                            checked={
                              visible.length > 0 && visible.every((p) => selected.includes(p.id))
                            }
                            onChange={(e) =>
                              setSelected((prev) =>
                                e.target.checked
                                  ? [...new Set([...prev, ...visible.map((p) => p.id)])]
                                  : prev.filter((id) => !visible.some((p) => p.id === id)),
                              )
                            }
                          />
                        </th>
                        <th>{tr("环境名称 / 编号")}</th>
                        <th>{tr("分组 / 标签")}</th>
                        <th>{tr("浏览器内核版本")}</th>
                        <th>{tr("代理连接")}</th>
                        <th>{tr("状态")}</th>
                        <th>{tr("最近启动")}</th>
                        <th className="operation-head">{tr("操作")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visible.map((p) => (
                        <tr key={p.id} className={selected.includes(p.id) ? "selected" : ""}>
                          <td className="check-cell">
                            <input
                              type="checkbox"
                              aria-label={tr("选择 {0}", p.name)}
                              checked={selected.includes(p.id)}
                              onChange={() => toggle(p.id)}
                            />
                          </td>
                          <td>
                            <div className="profile-cell">
                              <span className={`profile-icon ${p.platform}`}>
                                <Globe2 size={19} />
                              </span>
                              <div>
                                <button
                                  className="name-button"
                                  disabled={active(p)}
                                  onClick={() => edit(p)}
                                  title={p.note || p.name}
                                >
                                  {p.name}
                                </button>
                                <small>
                                  {p.platform === "windows"
                                    ? "Windows"
                                    : p.platform === "macos"
                                      ? "macOS"
                                      : p.platform === "android"
                                        ? "Android"
                                        : "Linux"}
                                  <span>·</span>
                                  {p.id.slice(0, 6).toUpperCase()}
                                  {p.fingerprint_generation_mode === FINGERPRINT_MODE_SAMPLED && (
                                    <>
                                      <span>·</span>
                                      {tr("真实样本")}
                                    </>
                                  )}
                                </small>
                              </div>
                            </div>
                          </td>
                          <td>
                            <span className="group-name">
                              <Folder size={13} />
                              {p.group}
                            </span>
                            {p.tags && (
                              <div className="tags">
                                {String(p.tags)
                                  .split(/[,，]/)
                                  .filter(Boolean)
                                  .slice(0, 2)
                                  .map((tag, i) => (
                                    <span key={i}>{tag}</span>
                                  ))}
                              </div>
                            )}
                          </td>
                          <td>{p.kernel_version || state.kernel}</td>
                          <td>
                            <div className="proxy-cell">
                              <span className="proxy-dot" />
                              {p.proxy_server
                                ? normalizeProxyServer(p.proxy_server)
                                : tr("本地网络")}
                            </div>
                            <small>
                              {p.proxy_server
                                ? normalizeProxyServer(p.proxy_server).split(":")[0].toUpperCase()
                                : tr("直连 · 无代理")}
                            </small>
                          </td>
                          <td>
                            <span className={`status ${p.status}`} title={p.error}>
                              <i />
                              {tr(labels[p.status])}
                            </span>
                            {p.error && (
                              <span className="error-tip" title={p.error}>
                                {p.error}
                              </span>
                            )}
                          </td>
                          <td className="date-cell">{stamp(p.last_open)}</td>
                          <td>
                            <div className="row-actions">
                              <button
                                className={active(p) ? "stop-button" : "start-button"}
                                disabled={busy || p.status === "stopping"}
                                onClick={() => operate(p, active(p) ? "stop" : "start")}
                              >
                                {p.status === "starting" || p.status === "stopping" ? (
                                  <LoaderCircle size={13} className="spin" />
                                ) : active(p) ? (
                                  <Square size={12} />
                                ) : (
                                  <Play size={13} />
                                )}{" "}
                                {active(p) ? tr("关闭") : tr("打开")}
                              </button>
                              <button
                                className="icon-button"
                                title={tr("编辑环境")}
                                aria-label={tr("编辑 {0}", p.name)}
                                disabled={active(p) || busy}
                                onClick={() => edit(p)}
                              >
                                <Pencil size={15} />
                              </button>
                              <details className="row-menu">
                                <summary aria-label={tr("更多操作 {0}", p.name)}>
                                  <MoreHorizontal size={18} />
                                </summary>
                                <div>
                                  <button
                                    disabled={busy}
                                    onClick={(e) => {
                                      e.currentTarget.closest("details")?.removeAttribute("open");
                                      operate(p, "copy");
                                    }}
                                  >
                                    <Copy size={14} />
                                    {tr("复制配置")}
                                  </button>
                                  <button
                                    disabled={!p.cdp}
                                    onClick={async (e) => {
                                      e.currentTarget.closest("details")?.removeAttribute("open");
                                      try {
                                        await navigator.clipboard.writeText(p.cdp);
                                        notify("CDP 地址已复制");
                                      } catch {
                                        notify(p.cdp);
                                      }
                                    }}
                                  >
                                    <Copy size={14} />
                                    {tr("复制 CDP 地址")}
                                  </button>
                                  <button
                                    disabled={busy}
                                    onClick={(e) => {
                                      e.currentTarget.closest("details")?.removeAttribute("open");
                                      operate(p, "prioritize");
                                    }}
                                  >
                                    {tr("设为优先使用")}
                                  </button>
                                  <button
                                    className="danger-text"
                                    disabled={active(p)}
                                    onClick={(e) => {
                                      e.currentTarget.closest("details")?.removeAttribute("open");
                                      setConfirm(p);
                                    }}
                                  >
                                    <Trash2 size={14} />
                                    {tr("删除环境")}
                                  </button>
                                </div>
                              </details>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {!filtered.length && (
                  <div className="empty">
                    <div className="empty-art">
                      <Monitor size={36} />
                      <span>
                        <Plus size={15} />
                      </span>
                    </div>
                    <h3>
                      {profiles.length ? tr("没有匹配的环境") : tr("创建你的第一个浏览器环境")}
                    </h3>
                    <p>
                      {profiles.length
                        ? tr("试试其他关键词，或调整筛选条件。")
                        : tr("独立的登录状态、固定的指纹配置，从这里开始。")}
                    </p>
                    {!profiles.length && (
                      <button className="primary" onClick={() => edit()}>
                        <Plus size={16} />
                        {tr("新建环境")}
                      </button>
                    )}
                  </div>
                )}

                <div className="pagination">
                  <span>
                    {filtered.length
                      ? tr(
                          "显示 {0}–{1} 条，共 {2} 条",
                          (actualPage - 1) * 10 + 1,
                          Math.min(actualPage * 10, filtered.length),
                          filtered.length,
                        )
                      : tr("暂无环境")}
                    <span className="page-size">{tr("10 条 / 页")}</span>
                  </span>
                  <div>
                    <button
                      disabled={actualPage <= 1}
                      onClick={() => setCurrent(actualPage - 1)}
                      aria-label={tr("上一页")}
                    >
                      ‹
                    </button>
                    <button className="current">{actualPage}</button>
                    <button
                      disabled={actualPage >= pages}
                      onClick={() => setCurrent(actualPage + 1)}
                      aria-label={tr("下一页")}
                    >
                      ›
                    </button>
                  </div>
                </div>
              </section>
              <div className="footnote">
                <Fingerprint size={15} />
                {tr("每个环境使用独立数据目录，关闭后保留登录状态。")}
                <span>{tr("R0Browser · 本地浏览器管理")}</span>
              </div>
            </>
          )}

          {page === "代理管理" && (
            <div className="library-stack">
              <section className="panel alternate">
                <div className="panel-heading">
                  <div className="heading-text">
                    <h2>{tr("代理库")}</h2>
                    <span className="muted">{tr("保存常用的代理，新建环境时可以直接选用")}</span>
                  </div>
                  {state.proxies.length > 0 && (
                    <button className="secondary danger-outline" onClick={removeAllProxies}>
                      <Trash2 size={14} />
                      {tr("删除全部")}
                    </button>
                  )}
                </div>
                {state.proxies.map((proxy) => (
                  <div className="list-row" key={proxy.id}>
                    <span className="list-icon">
                      <Network size={21} />
                    </span>
                    <div>
                      <strong>{proxy.name}</strong>
                      <small>
                        {normalizeProxyServer(proxy.server)} ·{" "}
                        {proxy.username ? tr("已配置认证") : tr("无认证")}
                        {proxy.usage > 0 ? ` · ${tr("{0} 个环境在用", proxy.usage)}` : ""}
                      </small>
                      {proxy.preproxy ? (
                        <small>
                          {tr("经前置代理")} {normalizeProxyServer(proxy.preproxy)}
                          {proxy.preproxy_username ? ` · ${tr("已配置认证")}` : ""}
                        </small>
                      ) : null}
                    </div>
                    <span className={`status ${proxy.has_password ? "running" : "stopped"}`}>
                      <i />
                      {proxy.has_password ? tr("带密码") : tr("无密码")}
                    </span>
                    <button
                      className="secondary"
                      onClick={() =>
                        setProxyForm({
                          id: proxy.id,
                          name: proxy.name,
                          server: proxy.server,
                          username: proxy.username,
                          password: "",
                          refresh_url: proxy.refresh_url ?? "",
                          has_password: proxy.has_password,
                          preproxy: proxy.preproxy ?? "",
                          preproxy_username: proxy.preproxy_username ?? "",
                          preproxy_password: "",
                          preproxy_enabled: !!proxy.preproxy,
                        })
                      }
                    >
                      <Pencil size={14} />
                      {tr("编辑")}
                    </button>
                    <button className="secondary" onClick={() => removeProxy(proxy)}>
                      <Trash2 size={14} />
                      {tr("删除")}
                    </button>
                  </div>
                ))}
                {!state.proxies.length && (
                  <Empty
                    title={tr("代理库还是空的")}
                    description={tr("新建一个代理，新建环境时就能直接选用。")}
                  />
                )}
              </section>
            </div>
          )}

          {page === "分组管理" && (
            <div className="group-grid">
              {groupRows.map((g) => (
                <div className="group-card" key={g.id || g.name}>
                  <button
                    className="group-open"
                    onClick={() => {
                      setGroup(g.name);
                      setStatus("全部状态");
                      setSearch("");
                      setPage("浏览器环境");
                    }}
                  >
                    <span className="list-icon">
                      <Folder size={23} />
                    </span>
                    <ArrowUpRight size={18} />
                    <h3>{g.name}</h3>
                    <p>
                      {g.usage}
                      {tr("个环境")}
                      <span>
                        · {profiles.filter((p) => p.group === g.name && p.status === "running").length}
                        {tr("个运行中")}
                      </span>
                    </p>
                  </button>
                  {g.id && (
                    <div className="group-actions">
                      <button
                        className="secondary"
                        onClick={() => setGroupForm({ id: g.id, name: g.name })}
                      >
                        <Pencil size={13} />
                        {tr("重命名")}
                      </button>
                      <button className="secondary" onClick={() => removeGroup(g)}>
                        <Trash2 size={13} />
                        {tr("删除")}
                      </button>
                    </div>
                  )}
                </div>
              ))}
              {!groupRows.length && (
                <section className="panel">
                  <Empty
                    title={tr("还没有分组")}
                    description={tr("创建一个分组，之后新建环境时就能直接选用。")}
                  />
                </section>
              )}
            </div>
          )}

          {page === "运行日志" && (
            <section className="panel alternate">
              <div className="panel-heading">
                <div>
                  <h2>{tr("最近活动")}</h2>
                  <span className="muted">{tr("最近 150 条记录")}</span>
                </div>
                <button
                  className="secondary"
                  disabled={diagnosticBusy}
                  onClick={() => void uploadFullDiagnostic()}
                >
                  <Upload size={15} />
                  {diagnosticBusy ? tr("正在上传诊断…") : tr("上传完整诊断")}
                </button>
              </div>
              <p className="muted">
                {tr(
                  "发生错误时会自动上传脱敏后的精简诊断；完整诊断仅在你点击后上传，压缩包不超过 8 MiB。",
                )}
              </p>
              {state.logs.map((log) => (
                <div className="list-row log-row" key={log.id}>
                  <span className="list-icon">
                    <ScrollText size={18} />
                  </span>
                  <div>
                    <strong>
                      {log.name}
                      <span>{tr(log.action)}</span>
                    </strong>
                    <small>{log.detail || tr("本地工作空间")}</small>
                  </div>
                  <time>{stamp(log.time)}</time>
                </div>
              ))}
              {!state.logs.length && (
                <Empty
                  title={tr("暂无运行记录")}
                  description={tr("创建或启动环境后，相关活动会显示在这里。")}
                />
              )}
            </section>
          )}

          {page === "团队环境" && teamWorkspace.enabled && (
            <TeamProfiles api={api} teams={teamWorkspace.teams} initialTeamId={inviteTeam} />
          )}
          {page === "AI MCP" && <McpPanel onNotify={notify} />}

          {page === "费用中心" && <BillingCenter />}
          {page === "个人中心" && <CloudAccount onSessionChange={onSessionChange} />}
          {page === "消息通知" && showMessages && (
            <TeamInvitations
              messages={teamInvitations}
              onOpenTeam={(teamId) => {
                setInviteTeam(teamId);
                setPage("团队环境");
              }}
            />
          )}

          {page === "设置" && (
            <section className="panel settings-panel">
              <h2>{tr("本地运行配置")}</h2>
              <p>{tr("管理器使用已安装并选中的 R0Browser 内核。")}</p>
              <dl>
                <dt>{tr("浏览器内核")}</dt>
                <dd>
                  Chromium {state.kernel}
                  <span className={`status ${state.kernel_available ? "running" : "error"}`}>
                    <i />
                    {state.kernel_available ? tr("可用") : tr("未找到")}
                  </span>
                </dd>
                <dt>{tr("数据保存位置")}</dt>
                <dd>{state.data_dir || tr("连接后显示")}</dd>
                <dt>{tr("代理密码")}</dt>
                <dd>{tr("使用本机密钥加密，仅当前用户可解密")}</dd>
                <dt>{tr("环境数据")}</dt>
                <dd>{tr("独立用户目录；删除环境记录时保留磁盘数据")}</dd>
                <dt>{tr("AI MCP")}</dt>
                <dd>
                  {tr("本机 AI 自动化入口，使用独立令牌并按环境隔离浏览器会话。")}
                  <button className="secondary settings-link" onClick={() => setPage("AI MCP")}>
                    <Bot size={14} />
                    {tr("打开 AI MCP 接入")}
                  </button>
                </dd>
                <dt>{tr("官方网站")}</dt>
                <dd>
                  <a
                    className="secondary settings-official-link"
                    href="https://www.r0browser.com/"
                    target="_blank"
                    rel="noreferrer"
                  >
                    <Globe2 size={14} />
                    {tr("访问 R0Browser 官方网站")}
                    <ArrowUpRight size={13} />
                  </a>
                </dd>
                <dt>R0Browser CLI</dt>
                <dd>
                  <a
                    className="secondary settings-official-link"
                    href="https://www.r0browser.com/docs/cli"
                    target="_blank"
                    rel="noreferrer"
                  >
                    {tr("查看命令行与 SDK 文档")}
                    <ArrowUpRight size={13} />
                  </a>
                </dd>
                <dt>{tr("管理器地址")}</dt>
                <dd>{location.origin}</dd>
              </dl>
              <ClientUpdater
                currentVersion={state.manager_version}
                focusRequested={focusClientUpdate}
                onFocused={() => setFocusClientUpdate(false)}
              />
              <KernelManager
                onChanged={() => void refresh()}
                focusProgress={focusKernelProgress}
                launchJobIds={launchKernelJobIds}
                onProgressFocused={() => setFocusKernelProgress(false)}
              />
            </section>
          )}
        </div>
      </main>
      <dialog
        className="account-exit-dialog"
        ref={exitDialog}
        aria-labelledby="exit-title"
        aria-describedby="exit-description"
        onCancel={(event) => {
          if (signingOut) event.preventDefault();
        }}
        onClose={() => {
          setExitOpen(false);
          accountButton.current?.focus();
        }}
      >
        <h2 id="exit-title">{tr("确定退出登录？")}</h2>
        <p id="exit-description">
          {tr("退出后将返回登录页，再次进入工作台需要重新登录。已打开的浏览器环境会继续运行。")}
        </p>
        {exitError && (
          <p className="cloud-error" role="alert">
            {tr(exitError)}
          </p>
        )}
        <div className="account-exit-actions">
          <button
            className="secondary"
            autoFocus
            disabled={signingOut}
            onClick={() => setExitOpen(false)}
          >
            {tr("取消")}
          </button>
          <button className="primary" disabled={signingOut} onClick={signOut}>
            {signingOut ? tr("正在退出…") : tr("确认退出")}
          </button>
        </div>
      </dialog>

      {editor && config && (
        <div className="overlay">
          <form
            className="editor"
            onSubmit={save}
            role="dialog"
            aria-modal="true"
            aria-labelledby="editor-title"
          >
            <div className="editor-heading">
              <div>
                <span className="eyebrow">BROWSER PROFILE</span>
                <h2 id="editor-title">{editor.id ? tr("编辑环境") : tr("新建浏览器环境")}</h2>
                <p>{tr("为新的工作环境，设置一份独立身份。")}</p>
              </div>
              <button
                type="button"
                className="icon-button"
                disabled={busy}
                onClick={() => setEditor(null)}
                aria-label={tr("关闭编辑面板")}
              >
                <X size={21} />
              </button>
            </div>
            <div className="editor-tabs">
              {["基本信息", "代理设置", "指纹设置", "高级设置"].map((t, i) => (
                <button
                  type="button"
                  key={t}
                  onClick={() => setTab(t)}
                  className={tab === t ? "active" : ""}
                >
                  <span>0{i + 1}</span>
                  {tr(t)}
                </button>
              ))}
            </div>
            <div className="editor-body">
              <div className="fields">
                {tab === "基本信息" && (
                  <>
                    <div className="section-title">
                      <Folder size={18} />
                      <div>
                        <h3>{tr("基本信息")}</h3>
                        <p>{tr("一个容易辨认的名字，让工作更有条理。")}</p>
                      </div>
                    </div>
                    <Field label={tr("环境名称")} required>
                      <input
                        autoFocus
                        maxLength={100}
                        placeholder={tr("例如：日常工作 / 测试环境 01")}
                        value={config.name}
                        onChange={(e) => change("name", e.target.value)}
                      />
                    </Field>
                    <div className="field-pair">
                      <Field label={tr("环境分组")}>
                        {groupDraft !== null ? (
                          <div className="input-action">
                            <input
                              autoFocus
                              placeholder={tr("新分组名称")}
                              value={groupDraft}
                              onChange={(e) => setGroupDraft(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key !== "Enter") return;
                                e.preventDefault();
                                const name = groupDraft.trim();
                                if (name) change("group", name);
                                setGroupDraft(null);
                              }}
                            />
                            <button
                              type="button"
                              title={tr("使用这个分组")}
                              onClick={() => {
                                const name = groupDraft.trim();
                                if (name) change("group", name);
                                setGroupDraft(null);
                              }}
                            >
                              <Check size={16} />
                            </button>
                          </div>
                        ) : (
                          <select value={config.group} onChange={(e) => pickGroup(e.target.value)}>
                            {[...new Set([...groups, config.group].filter(Boolean))]
                              .sort()
                              .map((g) => (
                                <option key={g} value={g}>
                                  {g}
                                </option>
                              ))}
                            <option value={NEW_GROUP}>{tr("＋ 新建分组")}</option>
                          </select>
                        )}
                        <small>{tr("选择已有的分组，或新建一个分组。")}</small>
                      </Field>
                      <Field label={tr("标签")}>
                        <input
                          placeholder={tr("工作, 测试（逗号分隔）")}
                          value={config.tags}
                          onChange={(e) => change("tags", e.target.value)}
                        />
                      </Field>
                    </div>
                    <Field label={tr("备注")}>
                      <textarea
                        placeholder={tr("记录环境用途或需要留意的事项…")}
                        value={config.note}
                        onChange={(e) => change("note", e.target.value)}
                      />
                    </Field>
                  </>
                )}

                {tab === "代理设置" && (
                  <>
                    <div className="section-title">
                      <Network size={18} />
                      <div>
                        <h3>{tr("网络连接")}</h3>
                        <p>{tr("留空使用本地网络，也可以为环境指定独立代理。")}</p>
                      </div>
                    </div>
                    <ProxyIpPanel
                      config={config}
                      proxies={state.proxies}
                      profileId={editor?.id ?? ""}
                      onChange={(key, value) => change(key as keyof Config, value)}
                      onPick={pickProxy}
                      onLocated={(hop) => locateProxy(hop)}
                      notify={notify}
                      notifyError={notifyError}
                    />
                    <label className="launch-option">
                      <input
                        type="checkbox"
                        checked={!!config.proxy_preproxy_enabled}
                        onChange={(e) => {
                          const wanted = e.target.checked;
                          change("proxy_preproxy_enabled", wanted);
                          if (!wanted) {
                            // The hop is not in use, so the fields it had are
                            // cleared away with it.
                            change("proxy_preproxy", "");
                            change("proxy_preproxy_username", "");
                            change("proxy_preproxy_password", "");
                          }
                        }}
                      />
                      <span>
                        <strong>{tr("需要前置代理")}</strong>
                        <small>
                          {tr(
                            "通常不用填写。管理器会先探测代理能不能直连，连不通时会自动使用系统代理连过去；这里也可以手动指定。",
                          )}
                        </small>
                      </span>
                    </label>
                    {config.proxy_preproxy_enabled && (
                      <>
                        <Field label={tr("前置代理")}>
                          <input
                            autoComplete="off"
                            placeholder={"socks5://127.0.0.1:1080"}
                            value={config.proxy_preproxy ?? ""}
                            onChange={(e) => change("proxy_preproxy", e.target.value)}
                          />
                        </Field>
                        <div className="field-pair">
                          <Field label={tr("前置代理用户名")}>
                            <input
                              autoComplete="off"
                              value={config.proxy_preproxy_username ?? ""}
                              onChange={(e) =>
                                change("proxy_preproxy_username", e.target.value)
                              }
                            />
                          </Field>
                          <Field label={tr("前置代理密码")}>
                            <input
                              type="password"
                              autoComplete="new-password"
                              placeholder={
                                config.has_preproxy_password ? tr("已保存；留空不修改") : ""
                              }
                              value={config.proxy_preproxy_password ?? ""}
                              onChange={(e) =>
                                change("proxy_preproxy_password", e.target.value)
                              }
                            />
                          </Field>
                        </div>
                        {config.has_preproxy_password && (
                          <button
                            type="button"
                            className="text-button"
                            onClick={() => change("proxy_preproxy_password", "")}
                          >
                            {tr("清除已保存的前置代理密码")}
                          </button>
                        )}
                      </>
                    )}
                    {config.proxy_id && (
                      <div className="info-box">
                        <Network size={18} />
                        <p>
                          {tr(
                            "这个环境使用代理库里的连接。密码保存在管理器中，不会显示在这里；改密码请到代理管理里修改这个代理。",
                          )}
                        </p>
                      </div>
                    )}
                    <div className="info-box">
                      <Network size={18} />
                      <p>{tr("代理用于此环境的浏览器网络连接。语言可在指纹设置中调整；时区由代理出口地址所在地决定。")}</p>
                    </div>
                  </>
                )}

                {tab === "指纹设置" && (
                  <>
                    <div className="section-title">
                      <Fingerprint size={19} />
                      <div>
                        <h3>{tr("环境身份")}</h3>
                        <p>{tr("同一环境始终使用保存的指纹种子。")}</p>
                      </div>
                    </div>
                    <Field label={tr("指纹生成方式")}>
                      <div className="readonly-value">
                        {config.fingerprint_generation_mode === FINGERPRINT_MODE_SAMPLED
                          ? tr("真实样本版")
                          : tr("稳定版")}
                      </div>
                      <small>
                        {config.fingerprint_generation_mode === FINGERPRINT_MODE_STABLE
                          ? tr("这个环境是用稳定版指纹生成的，创建时已经固定；新建的环境都使用真实样本版。")
                          : fingerprintCapabilities.sampled
                            ? tr(
                                "真实样本版使用匿名聚合的真实设备权重：Windows 与 macOS 由云端生成，Linux 与 Android 由内核按模板与种子生成。",
                              )
                            : tr("当前服务端未开放真实样本版指纹生成器，无法新建环境。")}
                      </small>
                    </Field>
                    {!editor.id && (
                      <Field label={tr("浏览器内核版本")}>
                        <select
                          value={loadingKernels ? "" : displayedKernelVersion}
                          disabled={busy || !kernelCatalog?.versions.length}
                          onChange={(e) => change("kernel_version", e.target.value)}
                        >
                          {loadingKernels ? (
                            <option value="">{tr("正在读取…")}</option>
                          ) : (
                            kernelOptions.map((version) => {
                              const available = kernelCatalog?.availableVersions?.has(version) ??
                                (version === state.kernel && state.kernel_available);
                              return (
                                <option key={version} value={version}>
                                  Chrome {version} · {tr(available ? "已下载" : "未下载")}
                                </option>
                              );
                            })
                          )}
                        </select>
                        {kernelCatalog && !kernelCatalog.versions.length && (
                          <small>
                            {kernelCatalog.failed
                              ? tr("无法读取内核发布列表，将使用本机默认版本。")
                              : tr("当前平台暂无已发布的内核，将使用本机默认版本。")}
                          </small>
                        )}
                      </Field>
                    )}
                    <Field label={tr("指纹模板")}>
                      <select
                        value={config.fingerprint_template_id}
                        disabled={Boolean(editor.id)}
                        onChange={(e) => selectFingerprintTemplate(e.target.value)}
                        required={!editor.id}
                      >
                        <option value="">
                          {fingerprintTemplates.length ? tr("请选择模板") : tr("暂无可用模板")}
                        </option>
                        {templateOptions.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.name} · {platformLabel(item.platform)}
                          </option>
                        ))}
                      </select>
                      <small>
                        {editor.id
                          ? tr("已有环境使用创建时的模板快照。")
                          : tr("模板由服务端管理，创建后保存一份独立快照。")}
                      </small>
                    </Field>
                    <Field label={tr("指纹种子")}>
                      <div className="input-action">
                        <input
                          value={config.fingerprint}
                          onChange={(e) => change("fingerprint", e.target.value)}
                        />
                        <button
                          type="button"
                          title={tr("生成新种子")}
                          onClick={() => change("fingerprint", fresh().fingerprint)}
                        >
                          <RefreshCw size={16} />
                        </button>
                      </div>
                      <small>{tr("更换种子会改变环境身份，不会清除已有登录数据。")}</small>
                    </Field>
                    <div className="field-pair">
                      <Field label={tr("操作系统")}>
                        <select
                          value={config.platform}
                          disabled={Boolean(editor.id) && Boolean(config.fingerprint_template_id)}
                          onChange={(e) => selectPlatform(e.target.value)}
                        >
                          <option value="windows">Windows</option>
                          <option value="macos">macOS</option>
                          <option value="linux">Linux</option>
                          <option value="android">Android</option>
                        </select>
                        <small>
                          {editor.id && config.fingerprint_template_id
                            ? tr("已有环境的指纹属于创建时的模板，系统随之固定。")
                            : tr("切换系统会同时换成该系统的指纹模板。")}
                        </small>
                      </Field>
                      <Field label={tr("时区")}>
                        <select
                          aria-label={tr("时区")}
                          value={config.timezone}
                          onChange={(e) => change("timezone", e.target.value)}
                        >
                          {timezones.map((t) => (
                            <option key={t} value={t}>
                              {t}
                            </option>
                          ))}
                        </select>
                        {config.proxy_server ? (
                          <small>{tr("有代理时，时区由代理出口地址所在地决定，保存时会自动改写。")}</small>
                        ) : null}
                      </Field>
                    </div>
                    <Field label={tr("代理位置")}>
                      <div className="geo-row">
                        <button
                          type="button"
                          className="secondary"
                          onClick={() => locateProxy()}
                          disabled={locating || !config.proxy_server}
                        >
                          {locating ? <LoaderCircle size={15} /> : <MapPin size={15} />}
                          {locating ? tr("正在获取…") : tr("重新获取时区与经纬度")}
                        </button>
                        {config.geo && config.geo.latitude !== undefined && (
                          <span className="geo-text">
                            {tr(
                              "{0} · {1} · {2}, {3}",
                              [config.geo.city, config.geo.country]
                                .filter(Boolean)
                                .join(" · ") || config.geo.ip || "",
                              config.geo.timezone || "",
                              config.geo.latitude,
                              config.geo.longitude,
                            )}
                          </span>
                        )}
                      </div>
                      <small>
                        {tr(
                          "保存环境时会自动通过该代理查询出口地址，取回时区与经纬度并写入指纹，不会泄露本机 IP。",
                        )}
                      </small>
                    </Field>
                    <Field label={tr("WebRTC 地址")}>
                      <select
                        value={config.webrtc_mode ?? "proxy"}
                        onChange={(e) => change("webrtc_mode", e.target.value)}
                      >
                        <option value="proxy">{tr("用代理 IP 覆盖（默认）")}</option>
                        <option value="hide">{tr("直接隐藏")}</option>
                      </select>
                      <small>
                        {tr(
                          "网站用 WebRTC 问起本机地址时：用代理 IP 覆盖会回答代理的出口地址，直接隐藏则不给任何地址。",
                        )}
                      </small>
                    </Field>
                    <Field label={tr("Cookie")}>
                      <div className="cookie-field">
                        <textarea
                          rows={6}
                          spellCheck={false}
                          placeholder={tr("粘贴 Cookie 的 JSON 数组")}
                          value={config.cookie_text ?? ""}
                          onChange={(e) => change("cookie_text", e.target.value)}
                        />
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => setCookieFormat(true)}
                        >
                          {tr("查看格式")}
                        </button>
                      </div>
                      <small>
                        {tr(
                          "浏览器打开环境时注入这些 Cookie。只写 name、value 和 domain 也可以，domain 可以写完整网址。它们只保存在本机，不会发给服务端。",
                        )}
                      </small>
                    </Field>
                    <label className="launch-option">
                      <input
                        type="checkbox"
                        checked={config.language_auto !== false}
                        onChange={(e) => change("language_auto", e.target.checked)}
                      />
                      <span>
                        <strong>
                          {tr("按出口国家自动设置语言")} <code>language_auto</code>
                        </strong>
                        <small>
                          {tr(
                            "网站会把浏览器语言和它看到的出口地址放在一起比较。打开后语言跟着代理出口的国家走，例如出口在日本就用日语；关掉后下面的语言由你自己决定。",
                          )}
                        </small>
                      </span>
                    </label>
                    <Field label={tr("浏览器语言")}>
                      <input
                        value={config.language}
                        placeholder="ja-JP,ja,en-US,en"
                        onChange={(e) => {
                          change("language", e.target.value);
                          // A language that is written down is the choice of
                          // the user, so it stops following the country.
                          change("language_auto", false);
                        }}
                      />
                      <small>
                        {config.language_auto !== false
                          ? tr(
                              "语言跟随代理出口的国家自动设置；在这里改一下就改为自行指定。",
                            )
                          : tr(
                              "按优先级排列，用英文逗号分隔，例如 zh-CN,zh,en-US,en。",
                            )}
                      </small>
                    </Field>
                  </>
                )}

                {tab === "高级设置" && (
                  <>
                    <div className="section-title">
                      <Settings size={18} />
                      <div>
                        <h3>{tr("启动配置")}</h3>
                        <p>{tr("打开环境后，直接进入你的工作页面。")}</p>
                      </div>
                    </div>
                    <Field label={tr("启动网址")}>
                      <input
                        value={config.url}
                        onChange={(e) => change("url", e.target.value)}
                        placeholder={"https://www.browserscan.net/"}
                      />
                    </Field>
                    <Field label={tr("工作序号")}>
                      <div className="readonly-value">
                        {config.worker_id ? String(config.worker_id) : tr("创建时自动分配")}
                      </div>
                      <small>
                        {tr(
                          "环境在管理器里的编号，创建时自动分配，用来区分同一台机器上的内核实例；删掉一个环境之后，它的编号会被新的环境接着用。",
                        )}
                      </small>
                    </Field>
                    <label className="launch-option">
                      <input
                        type="checkbox"
                        checked={config.cdp_anti_detection}
                        onChange={(e) => change("cdp_anti_detection", e.target.checked)}
                      />
                      <span>
                        <strong>
                          {tr("CDP 反检测")} <code>cdp_fp</code>
                        </strong>
                        <small>
                          {tr(
                            "规避控制台调试或自动化检测；启用后禁用 console.* 上报并使 debugger 语句失效。",
                          )}
                        </small>
                      </span>
                    </label>
                    <label className="launch-option">
                      <input
                        type="checkbox"
                        checked={config.headless}
                        onChange={(e) => change("headless", e.target.checked)}
                      />
                      <span>
                        <strong>
                          {tr("无头模式")} <code>headless</code>
                        </strong>
                        <small>
                          {tr(
                            "打开时不显示浏览器窗口，适合批量和自动化场景；指纹与代理照常生效。",
                          )}
                        </small>
                      </span>
                    </label>
                    <Field label={tr("浏览器内核")}>
                      <div className="readonly">
                        <Globe2 size={18} />
                        R0Browser · Chromium {loadingKernels ? tr("正在读取…") : displayedKernelVersion}
                        <span>{tr("环境绑定版本")}</span>
                      </div>
                    </Field>
                    <div className="info-box">
                      <CheckCircle2 size={18} />
                      <p>
                        {tr(
                          "每个环境自动分配独立数据目录与 CDP 端口。打开后可在列表的更多操作中复制连接地址。",
                        )}
                      </p>
                    </div>
                  </>
                )}
              </div>
              <aside className="preview">
                <div className="preview-top">
                  <Fingerprint size={24} />
                  <span>{tr("环境概览")}</span>
                </div>
                <h3>{config.name || tr("未命名环境")}</h3>
                <span className="preview-group">{config.group || tr("未分组")}</span>
                <dl>
                  <dt>{tr("浏览器")}</dt>
                  <dd>R0Browser {loadingKernels ? tr("正在读取…") : displayedKernelVersion.split(".")[0]}</dd>
                  <dt>{tr("操作系统")}</dt>
                  <dd>{config.platform}</dd>
                  <dt>{tr("指纹生成")}</dt>
                  <dd>
                    {config.fingerprint_generation_mode === FINGERPRINT_MODE_SAMPLED
                      ? tr("真实样本版")
                      : tr("稳定版")}
                  </dd>
                  <dt>{tr("网络")}</dt>
                  <dd>{normalizeProxyServer(config.proxy_server) || tr("本地网络 · 直连")}</dd>
                  <dt>{tr("时区")}</dt>
                  <dd>{config.timezone}</dd>
                  <dt>{tr("语言")}</dt>
                  <dd>{config.language}</dd>
                </dl>
                <div className="preview-footer">
                  <CheckCircle2 size={16} />
                  {tr("独立存储浏览器会话")}
                </div>
              </aside>
            </div>
            <footer className="editor-footer">
              <span>
                <Fingerprint size={15} />
                {tr("非敏感配置同步云端，密码与会话保存在本机")}
              </span>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => setEditor(null)}
              >
                {tr("取消")}
              </button>
              {!editor.id && (
                <button
                  type="button"
                  className="secondary"
                  disabled={busy || loadingKernels}
                  onClick={() => save(undefined, true)}
                >
                  <Play size={15} />
                  {tr("创建并打开")}
                </button>
              )}
              <button className="primary" disabled={busy || loadingKernels}>
                {busy || loadingKernels ? <LoaderCircle size={16} className="spin" /> : <Check size={16} />}
                {tr("保存环境")}
              </button>
            </footer>
          </form>
        </div>
      )}

      {billingPrompt && (
        <div className="overlay billing-prompt-overlay">
          <div
            className="confirm billing-prompt"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="billing-prompt-title"
            aria-describedby="billing-prompt-description"
          >
            <AlertCircle size={29} />
            <h2 id="billing-prompt-title">{tr("授权已到期，无法保存环境")}</h2>
            <p id="billing-prompt-description">
              {tr("当前授权已到期或不可用，请充值或续费后再创建新的浏览器环境。")}
            </p>
            <small>{tr(billingPrompt)}</small>
            <div>
              <button
                type="button"
                className="secondary"
                autoFocus
                onClick={() => setBillingPrompt(null)}
              >
                {tr("暂不充值")}
              </button>
              <button type="button" className="primary" onClick={openBilling}>
                {tr("去充值")}
              </button>
            </div>
          </div>
        </div>
      )}

      <dialog
        ref={kernelDialog}
        className="confirm kernel-update-dialog"
        aria-labelledby="kernel-update-title"
        aria-describedby="kernel-update-description"
        onCancel={(event) => {
          event.preventDefault();
          if (!busy) setKernelPrompts((current) => current.slice(1));
        }}
      >
        {kernelPrompt && (
          <>
            <Download size={27} aria-hidden="true" />
            <h2 id="kernel-update-title">
              {tr(kernelInstallPrompt ? "需要下载内核" : "内核有可用更新")}
            </h2>
            <p id="kernel-update-description">
              {tr(
                kernelInstallPrompt
                  ? "此环境需要 Chrome {0}。下载并安装后会自动打开环境。"
                  : "内核 {0} 有同版本更新。更新完成后会打开环境，也可以继续使用当前内核。",
                kernelPrompt.update.version,
              )}
              {kernelPrompt.targets.length > 1 &&
                ` ${tr("此选择将用于 {0} 个环境。", kernelPrompt.targets.length)}`}
            </p>
            <small className="kernel-update-filename">{kernelPrompt.update.filename}</small>
            {kernelPrompt.error && <p role="alert">{tr(kernelPrompt.error)}</p>}
            <div>
              <button
                ref={continueWithKernelButton}
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => chooseKernelUpdate(false)}
              >
                {tr(kernelInstallPrompt ? "取消" : "继续使用")}
              </button>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => chooseKernelUpdate(true)}
              >
                {tr(kernelInstallPrompt ? "下载并安装" : "更新内核")}
              </button>
            </div>
          </>
        )}
      </dialog>

      {confirm && (
        <div className="overlay">
          <div className="confirm" role="alertdialog" aria-modal="true">
            <Trash2 size={27} />
            <h2>
              {tr("删除「")}
              {confirm.name}」？
            </h2>
            <p>
              {tr(
                "此操作删除管理器中的环境记录。浏览器数据目录会保留在磁盘，不会清除其中的会话文件。",
              )}
            </p>
            <div>
              <button className="secondary" onClick={() => setConfirm(null)}>
                {tr("取消")}
              </button>
              <button className="danger" disabled={busy} onClick={() => operate(confirm, "delete")}>
                {tr("删除环境")}
              </button>
            </div>
          </div>
        </div>
      )}

      {batchDelete && (
        <div className="overlay">
          <div className="confirm" role="alertdialog" aria-modal="true">
            <Trash2 size={27} />
            <h2>{tr("删除选中的 {0} 个环境？", selectedProfiles.length)}</h2>
            <p>
              {tr(
                "此操作删除管理器中的环境记录。浏览器数据目录会保留在磁盘，不会清除其中的会话文件。正在运行的环境不会被删除。",
              )}
            </p>
            <div>
              <button className="secondary" onClick={() => setBatchDelete(false)}>
                {tr("取消")}
              </button>
              <button className="danger" disabled={busy} onClick={batchDeleteProfiles}>
                {tr("删除环境")}
              </button>
            </div>
          </div>
        </div>
      )}

      {cookieFormat && (
        <div className="overlay">
          <div className="confirm cookie-format" role="dialog" aria-modal="true">
            <button
              className="icon-button"
              onClick={() => setCookieFormat(false)}
              aria-label={tr("关闭")}
            >
              <X size={20} />
            </button>
            <h2>{tr("Cookie 导入格式")}</h2>
            <textarea readOnly spellCheck={false} value={COOKIE_FORMAT} />
            <div>
              <button
                className="secondary"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(COOKIE_FORMAT);
                    notify(tr("格式已复制"));
                  } catch {
                    // The web view of the macOS client can refuse the
                    // clipboard, so the format is shown instead of being
                    // silently lost.
                    notify(COOKIE_FORMAT);
                  }
                }}
              >
                <Copy size={15} />
                {tr("复制")}
              </button>
              <button onClick={() => setCookieFormat(false)}>{tr("关闭")}</button>
            </div>
          </div>
        </div>
      )}

      {proxyForm && (
        <div className="overlay proxy-overlay">
          <form
            className="confirm library-form proxy-library-form"
            role="dialog"
            aria-modal="true"
            onSubmit={(e) => {
              e.preventDefault();
              saveProxy();
            }}
          >
            <h2>{proxyForm.id ? tr("编辑代理") : tr("新建代理")}</h2>
            <p>{tr("保存后可以在新建环境时直接选用这个代理。密码由管理器加密保管。")}</p>
            <Field label={tr("代理名称")}>
              <input
                autoFocus
                maxLength={100}
                placeholder={tr("例如：东京主力")}
                value={proxyForm.name}
                onChange={(e) => setProxyForm({ ...proxyForm, name: e.target.value })}
              />
            </Field>
            <ProxyFields
              value={{
                server: proxyForm.server,
                username: proxyForm.username,
                password: proxyForm.password,
                refresh_url: proxyForm.refresh_url,
                preproxy: proxyForm.preproxy,
                preproxy_username: proxyForm.preproxy_username,
                preproxy_password: proxyForm.preproxy_password,
              }}
              onChange={(key, value) =>
                // The form is changed field by field, and the reading of the
                // form is not fresh every time, so the newest one is built
                // from the form that is there now.
                setProxyForm((prev) => (prev ? { ...prev, [key]: value } : prev))
              }
              hasPassword={!!proxyForm.has_password}
              // The credential of a proxy that is being changed stays on the
              // machine of the manager, so the check can use it.
              savedProxyId={proxyForm.id || ""}
              onPreproxyFound={(hop) =>
                setProxyForm((prev) =>
                  prev
                    ? {
                        ...prev,
                        preproxy: hop.server,
                        preproxy_username: hop.username,
                        preproxy_password: hop.password,
                        // The hop was found, so it is in use.
                        preproxy_enabled: true,
                      }
                    : prev,
                )
              }
              notify={notify}
              notifyError={notifyError}
            />
            <label className="launch-option">
              <input
                type="checkbox"
                checked={proxyForm.preproxy_enabled}
                onChange={(e) =>
                  setProxyForm({
                    ...proxyForm,
                    preproxy_enabled: e.target.checked,
                    // The hop is not in use, so the fields it had are cleared
                    // away with it.
                    preproxy: e.target.checked ? proxyForm.preproxy : "",
                    preproxy_username: e.target.checked ? proxyForm.preproxy_username : "",
                    preproxy_password: e.target.checked ? proxyForm.preproxy_password : "",
                  })
                }
              />
              <span>
                <strong>{tr("需要前置代理")}</strong>
                <small>
                  {tr(
                    "通常不用填写。管理器会先探测代理能不能直连，连不通时会自动使用系统代理连过去；这里也可以手动指定。",
                  )}
                </small>
              </span>
            </label>
            {proxyForm.preproxy_enabled && (
              <>
                <Field label={tr("前置代理")}>
                  <input
                    autoComplete="off"
                    placeholder={"socks5://127.0.0.1:1080"}
                    value={proxyForm.preproxy}
                    onChange={(e) =>
                      setProxyForm({ ...proxyForm, preproxy: e.target.value })
                    }
                  />
                </Field>
                <div className="field-pair">
                  <Field label={tr("前置代理用户名")}>
                    <input
                      autoComplete="off"
                      value={proxyForm.preproxy_username}
                      onChange={(e) =>
                        setProxyForm({ ...proxyForm, preproxy_username: e.target.value })
                      }
                    />
                  </Field>
                  <Field label={tr("前置代理密码")}>
                    <input
                      type="password"
                      autoComplete="new-password"
                      placeholder={proxyForm.id ? tr("已保存；留空不修改") : ""}
                      value={proxyForm.preproxy_password}
                      onChange={(e) =>
                        setProxyForm({ ...proxyForm, preproxy_password: e.target.value })
                      }
                    />
                  </Field>
                </div>
              </>
            )}
            <div className="form-actions">
              <button className="secondary" type="button" onClick={() => setProxyForm(null)}>
                {tr("取消")}
              </button>
              <button type="submit" disabled={busy}>
                {proxyForm.id ? tr("保存") : tr("创建")}
              </button>
            </div>
          </form>
        </div>
      )}

      {groupForm && (
        <div className="overlay">
          <form
            className="confirm library-form"
            role="dialog"
            aria-modal="true"
            onSubmit={(e) => {
              e.preventDefault();
              saveGroup();
            }}
          >
            <h2>{groupForm.id ? tr("重命名分组") : tr("创建分组")}</h2>
            <p>{tr("分组用来整理环境。创建之后，新建环境时就能直接选用。")}</p>
            <label className="field">
              <span>{tr("分组名称")}</span>
              <input
                autoFocus
                maxLength={100}
                placeholder={tr("例如：日常工作")}
                value={groupForm.name}
                onChange={(e) => setGroupForm({ ...groupForm, name: e.target.value })}
              />
            </label>
            <div className="form-actions">
              <button className="secondary" type="button" onClick={() => setGroupForm(null)}>
                {tr("取消")}
              </button>
              <button type="submit" disabled={busy}>
                {groupForm.id ? tr("保存") : tr("创建")}
              </button>
            </div>
          </form>
        </div>
      )}

      {danger && (
        <div className="overlay">
          <div className="confirm" role="alertdialog" aria-modal="true">
            <Trash2 size={27} />
            <h2>{danger.title}</h2>
            <p>{danger.description}</p>
            <div>
              <button className="secondary" onClick={() => setDanger(null)}>
                {tr("取消")}
              </button>
              <button className="danger" disabled={busy} onClick={runDanger}>
                {tr("删除")}
              </button>
            </div>
          </div>
        </div>
      )}

      {full && (
        <div className="overlay">
          <div className="confirm" role="alertdialog" aria-modal="true">
            <AlertCircle size={27} />
            <h2>{tr("环境已满")}</h2>
            <p>
              {tr(
                "这台机器最多同时管理 {0} 个环境。删掉一个环境之后，它的编号会被新的环境接着用。",
                environmentLimit,
              )}
            </p>
            <div>
              <button className="primary" onClick={() => setFull(false)}>
                {tr("知道了")}
              </button>
            </div>
          </div>
        </div>
      )}

      {help && (
        <div className="overlay">
          <div className="confirm help-dialog" role="dialog" aria-modal="true">
            <button
              className="icon-button"
              onClick={() => setHelp(false)}
              aria-label={tr("关闭说明")}
            >
              <X size={20} />
            </button>
            <Leaf size={28} />
            <h2>{tr("开始使用 R0Browser")}</h2>
            <ol>
              <li>{tr("新建环境，填写名称与分组。")}</li>
              <li>{tr("按需设置代理、指纹种子和语言；设了代理时，时区由代理出口地址所在地决定。")}</li>
              <li>{tr("保存后点击“打开”，启动独立浏览器。")}</li>
              <li>{tr("关闭后再次打开，继续使用保存的会话。")}</li>
            </ol>
            <p>
              {tr(
                "复制配置会生成新种子，不复制 Cookie。导入导出使用 JSON 配置，不包含会话；导出不包含密码。",
              )}
            </p>
            <p>
              {hostOs === "darwin"
                ? tr(
                    "打开环境时管理器窗口会收起，只留环境的浏览器在前面；环境关闭后管理器窗口自动恢复，点程序坞图标也能随时打开。",
                  )
                : tr(
                    "打开环境时管理器窗口会关闭，只留环境的浏览器在前面；环境关闭后管理器窗口自动恢复，双击桌面图标也能随时打开。",
                  )}
            </p>
            <button className="primary" onClick={() => setHelp(false)}>
              {tr("知道了")}
              <ArrowRight size={16} />
            </button>
          </div>
        </div>
      )}

      {toast && (
        <div className={`toast ${toast.bad ? "bad" : ""}`} role="status">
          {toast.bad ? <AlertCircle size={19} /> : <CheckCircle2 size={19} />}
          <span>{tr(toast.text)}</span>
          {toast.action === "billing" && (
            <button className="toast-action" onClick={openBilling}>
              {tr("去充值")}
            </button>
          )}
          {toast.action === "kernels" && (
            <button className="toast-action" onClick={openKernelProgress}>
              <Download size={14} />
              {tr("查看下载进度")}
            </button>
          )}
          <button onClick={() => setToast(null)} aria-label={tr("关闭提示")}>
            <X size={16} />
          </button>
        </div>
      )}
    </div>
  );
}
function Stat({
  label,
  value,
  hint,
  icon,
  green = false,
}: {
  label: string;
  value: number;
  hint: string;
  icon: React.ReactNode;
  green?: boolean;
}) {
  return (
    <div className={`stat ${green ? "green" : ""}`}>
      <div>
        <span>{label}</span>
        <strong>{value.toString().padStart(2, "0")}</strong>
        <small>{hint}</small>
      </div>
      <div className="stat-icon">{icon}</div>
    </div>
  );
}
function Empty({ title, description }: { title: string; description: string }) {
  return (
    <div className="empty">
      <span className="list-icon">
        <Layers size={27} />
      </span>
      <h3>{title}</h3>
      <p>{description}</p>
    </div>
  );
}
initializeLanguage().then(() =>
  createRoot(document.getElementById("root")!).render(
    <ManagerShell>
      <LoginGate>
        {(user, onSessionChange, connectionNotice, origin) => (
          <App
            key={`${origin}/${user.id || user.email}`}
            user={user}
            origin={origin}
            onSessionChange={onSessionChange}
            connectionNotice={connectionNotice}
          />
        )}
      </LoginGate>
    </ManagerShell>,
  ),
);
