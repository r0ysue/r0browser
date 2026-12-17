import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  Folder,
  Layers3,
  LoaderCircle,
  Monitor,
  Play,
  RefreshCw,
  Search,
  Square,
  Upload,
} from "lucide-react";
import { t as tr } from "./i18n";
import "./TeamProfiles.css";

export type Team = { id: string; name: string; role: "OWNER" | "ADMIN" | "MEMBER" };

type NamedItem = { id: string; name: string };
type Profile = NamedItem & {
  group_id: string;
  status: "starting" | "running" | "stopping" | "stopped" | "error";
  error?: string;
};
type Details = { groups: NamedItem[]; profiles: Profile[] };
type Api = (path: string, body?: unknown) => Promise<any>;

const active = (status: Profile["status"]) =>
  status === "starting" || status === "running" || status === "stopping";

const statusText: Record<Profile["status"], string> = {
  starting: "启动中",
  running: "运行中",
  stopping: "关闭中",
  stopped: "已关闭",
  error: "启动失败",
};

function errorText(error: unknown) {
  return tr(error instanceof Error ? error.message : "请求失败");
}

export default function TeamProfiles({
  api,
  teams,
  initialTeamId = "",
}: {
  api: Api;
  teams: Team[];
  initialTeamId?: string;
}) {
  const [selectedTeam, setSelectedTeam] = useState(initialTeamId);
  const team = teams.find((entry) => entry.id === selectedTeam) || teams[0];

  if (!team) {
    return (
      <section className="team-profiles" aria-label={tr("团队环境")}>
        <div className="team-profiles__panel team-profiles__empty">
          <Layers3 size={26} aria-hidden="true" />
          <strong>{tr("当前账号尚未加入团队。")}</strong>
        </div>
      </section>
    );
  }

  return (
    <TeamWorkspace
      key={team.id}
      api={api}
      team={team}
      teams={teams}
      onTeamChange={setSelectedTeam}
    />
  );
}

function TeamWorkspace({
  api,
  team,
  teams,
  onTeamChange,
}: {
  api: Api;
  team: Team;
  teams: Team[];
  onTeamChange: (teamId: string) => void;
}) {
  const mayPublish = team.role === "OWNER" || team.role === "ADMIN";
  const basePath = "team-workspaces/" + team.id;
  const [details, setDetails] = useState<Details | null>(null);
  const [sources, setSources] = useState<NamedItem[] | null>(null);
  const [sourceId, setSourceId] = useState("");
  const [publishGroup, setPublishGroup] = useState("");
  const [groupFilter, setGroupFilter] = useState("");
  const [search, setSearch] = useState("");
  const [request, setRequest] = useState<{ key: string; id: string }>();
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [profileErrors, setProfileErrors] = useState<Record<string, string>>({});

  const load = useCallback(() => api(basePath) as Promise<Details>, [api, basePath]);
  const hasActiveProfile = details?.profiles.some((profile) => active(profile.status)) ?? false;

  useEffect(() => {
    let cancelled = false;
    load()
      .then((next) => {
        if (!cancelled) setDetails(next);
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason));
      });
    return () => {
      cancelled = true;
    };
  }, [load]);

  useEffect(() => {
    if (!hasActiveProfile || busy) return;
    let cancelled = false;
    let timer: number;
    const poll = async () => {
      try {
        const next = await load();
        if (!cancelled) setDetails(next);
      } catch {
        // Preserve the last known state during a transient status check failure.
      }
      if (!cancelled) timer = window.setTimeout(poll, 2500);
    };
    timer = window.setTimeout(poll, 2500);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [busy, hasActiveProfile, load]);

  async function run(action: string, work: () => Promise<void>) {
    setBusy(action);
    setMessage("");
    setError("");
    try {
      await work();
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy("");
    }
  }

  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!sourceId || !publishGroup) return;
    const key = [sourceId, publishGroup].join("/");
    const requestId = request?.key === key ? request.id : crypto.randomUUID();
    setRequest({ key, id: requestId });
    await run("publish", async () => {
      await api(basePath + "/publish", {
        source_profile_id: sourceId,
        group_id: publishGroup,
        request_id: requestId,
      });
      setSources(null);
      setSourceId("");
      setPublishGroup("");
      setRequest(undefined);
      setMessage(tr("已发布团队环境"));
      setDetails(await load());
    });
  }

  async function changeProfileState(profile: Profile) {
    setBusy(profile.id);
    setError("");
    setProfileErrors((errors) => ({ ...errors, [profile.id]: "" }));
    const action = active(profile.status) ? "stop" : "open";
    try {
      await api(basePath + "/profiles/" + profile.id + "/" + action, {});
    } catch (reason) {
      setProfileErrors((errors) => ({ ...errors, [profile.id]: errorText(reason) }));
    }
    try {
      setDetails(await load());
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy("");
    }
  }

  const namesByGroup = new Map(details?.groups.map((group) => [group.id, group.name]));
  const activeGroup = namesByGroup.has(groupFilter) ? groupFilter : "";
  const needle = search.trim().toLocaleLowerCase();
  const profiles =
    details?.profiles.filter(
      (profile) =>
        (!activeGroup || profile.group_id === activeGroup) &&
        (!needle || profile.name.toLocaleLowerCase().includes(needle)),
    ) || [];

  return (
    <section className="team-profiles" aria-label={tr("团队环境")}>
      <div className="team-profiles__panel">
        <div className="team-profiles__toolbar">
          <div className="team-profiles__team">
            <span className="team-profiles__team-icon">
              <Layers3 size={19} aria-hidden="true" />
            </span>
            <div className="team-profiles__team-label">
              <span>{tr("团队")}</span>
              {teams.length > 1 ? (
                <select
                  aria-label={tr("团队")}
                  value={team.id}
                  onChange={(event) => onTeamChange(event.target.value)}
                  disabled={!!busy}
                >
                  {teams.map((entry) => (
                    <option key={entry.id} value={entry.id}>
                      {entry.name}
                    </option>
                  ))}
                </select>
              ) : (
                <strong title={team.name}>{team.name}</strong>
              )}
            </div>
          </div>
          <div className="team-profiles__actions">
            <button
              type="button"
              className="team-profiles__button"
              disabled={!!busy}
              onClick={() => void run("refresh", async () => setDetails(await load()))}
            >
              {busy === "refresh" ? (
                <LoaderCircle className="team-profiles__spinner" size={15} aria-hidden="true" />
              ) : (
                <RefreshCw size={15} aria-hidden="true" />
              )}
              {tr("刷新")}
            </button>
            {mayPublish && (
              <button
                type="button"
                className="team-profiles__button team-profiles__button--primary"
                aria-expanded={sources !== null}
                aria-controls="team-profile-publish"
                disabled={!!busy || !details}
                onClick={() => {
                  if (sources !== null) setSources(null);
                  else
                    void run("sources", async () =>
                      setSources(await api("team-workspaces/publish-sources")),
                    );
                }}
              >
                {busy === "sources" ? (
                  <LoaderCircle className="team-profiles__spinner" size={15} aria-hidden="true" />
                ) : (
                  <Upload size={15} aria-hidden="true" />
                )}
                {tr("发布给团队")}
              </button>
            )}
          </div>
        </div>

        {error && (
          <p className="team-profiles__notice team-profiles__notice--error" role="alert">
            <AlertCircle size={16} aria-hidden="true" />
            {error}
          </p>
        )}
        {message && (
          <p className="team-profiles__notice" role="status">
            {message}
          </p>
        )}

        {mayPublish && sources !== null && details && (
          <form id="team-profile-publish" className="team-profiles__publish" onSubmit={publish}>
            <label>
              <span>{tr("本机环境")}</span>
              <select
                value={sourceId}
                onChange={(event) => setSourceId(event.target.value)}
                disabled={!!busy}
              >
                <option value="">{tr("选择环境")}</option>
                {sources.map((source) => (
                  <option key={source.id} value={source.id}>
                    {source.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>{tr("团队分组")}</span>
              <select
                value={publishGroup}
                onChange={(event) => setPublishGroup(event.target.value)}
                disabled={!!busy}
              >
                <option value="">{tr("选择分组")}</option>
                {details.groups.map((group) => (
                  <option key={group.id} value={group.id}>
                    {group.name}
                  </option>
                ))}
              </select>
            </label>
            <div className="team-profiles__actions">
              <button
                className="team-profiles__button team-profiles__button--primary"
                type="submit"
                disabled={!!busy || !sourceId || !publishGroup}
              >
                {tr(busy === "publish" ? "处理中…" : "发布配置")}
              </button>
              <button
                className="team-profiles__button"
                type="button"
                onClick={() => setSources(null)}
                disabled={!!busy}
              >
                {tr("取消")}
              </button>
            </div>
            {!sources.length && <p>{tr("本机没有可发布的已登记环境。")}</p>}
            {!details.groups.length && <p>{tr("请先在团队管理中创建分组。")}</p>}
          </form>
        )}

        {details && details.profiles.length > 0 && (
          <div className="team-profiles__filters">
            <label className="team-profiles__search">
              <Search size={16} aria-hidden="true" />
              <input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                aria-label={tr("搜索团队环境")}
                placeholder={tr("搜索团队环境")}
              />
            </label>
            <label className="team-profiles__group">
              <Folder size={16} aria-hidden="true" />
              <select
                aria-label={tr("按分组筛选")}
                value={activeGroup}
                onChange={(event) => setGroupFilter(event.target.value)}
              >
                <option value="">{tr("全部分组")}</option>
                {details.groups.map((group) => (
                  <option key={group.id} value={group.id}>
                    {group.name}
                  </option>
                ))}
              </select>
            </label>
            <span className="team-profiles__count">{tr("{0} 个环境", profiles.length)}</span>
          </div>
        )}

        {profiles.length > 0 ? (
          <div className="team-profiles__table">
            <table>
              <thead>
                <tr>
                  <th scope="col">{tr("环境名称")}</th>
                  <th scope="col">{tr("分组")}</th>
                  <th scope="col">{tr("本机状态")}</th>
                  <th scope="col">{tr("操作")}</th>
                </tr>
              </thead>
              <tbody>
                {profiles.map((profile) => {
                  const isActive = active(profile.status);
                  const isBusy = busy === profile.id;
                  const displayState = isBusy
                    ? isActive
                      ? "stopping"
                      : "starting"
                    : profile.status;
                  const problem = isBusy
                    ? ""
                    : profileErrors[profile.id] ||
                      (profile.status === "error" && profile.error ? tr(profile.error) : "");
                  const problemId = problem ? "team-profile-error-" + profile.id : undefined;
                  return (
                    <tr key={profile.id}>
                      <th scope="row">
                        <div className="team-profiles__profile">
                          <span className="team-profiles__profile-icon">
                            <Monitor size={17} aria-hidden="true" />
                          </span>
                          <span className="team-profiles__profile-name">{profile.name}</span>
                        </div>
                        {problem && (
                          <p className="team-profiles__profile-error" id={problemId} role="alert">
                            <AlertCircle size={15} aria-hidden="true" />
                            {problem}
                          </p>
                        )}
                      </th>
                      <td>{namesByGroup.get(profile.group_id) || "—"}</td>
                      <td>
                        <span className="team-profiles__status" data-state={displayState}>
                          {tr(statusText[displayState] || "已关闭")}
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className={
                            "team-profiles__button team-profiles__button--row" +
                            (isActive ? "" : " team-profiles__button--open")
                          }
                          aria-describedby={problemId}
                          disabled={!!busy || profile.status === "stopping"}
                          onClick={() => void changeProfileState(profile)}
                        >
                          {isBusy ? (
                            <LoaderCircle
                              className="team-profiles__spinner"
                              size={14}
                              aria-hidden="true"
                            />
                          ) : isActive ? (
                            <Square size={13} aria-hidden="true" />
                          ) : (
                            <Play size={14} aria-hidden="true" />
                          )}
                          {tr(isActive ? "关闭" : "打开")}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : details ? (
          <div className="team-profiles__empty">
            {details.profiles.length ? (
              <Search size={26} aria-hidden="true" />
            ) : (
              <Layers3 size={26} aria-hidden="true" />
            )}
            <strong>
              {tr(details.profiles.length ? "没有符合条件的团队环境" : "这个团队还没有可用环境。")}
            </strong>
            {details.profiles.length > 0 && (
              <button
                type="button"
                className="team-profiles__button"
                onClick={() => {
                  setSearch("");
                  setGroupFilter("");
                }}
              >
                {tr("清除筛选")}
              </button>
            )}
          </div>
        ) : !error ? (
          <div className="team-profiles__empty" role="status">
            <LoaderCircle className="team-profiles__spinner" size={24} aria-hidden="true" />
            {tr("加载中")}
          </div>
        ) : null}
      </div>
    </section>
  );
}
