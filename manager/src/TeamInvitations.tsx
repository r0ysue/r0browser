import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight, Bell, CheckCircle2, LoaderCircle, RefreshCw, UsersRound } from "lucide-react";
import { dateLocale, t as tr } from "./i18n";
import "./TeamInvitations.css";

type Invitation = {
  id: string;
  team_name: string;
  inviter_name: string;
  invited_at: string;
  expires_at: string;
};

type Inbox = { enabled: boolean; invitations: Invitation[] };
type Account = { id: string; origin: string };
type Api = (path: string, body?: unknown, headers?: Record<string, string>) => Promise<any>;

function errorText(reason: unknown) {
  return reason instanceof Error ? reason.message : "请求失败";
}

function showDate(value: string) {
  return new Date(value).toLocaleString(dateLocale(), { dateStyle: "medium", timeStyle: "short" });
}

export function useTeamInvitations(
  api: Api,
  enabled: boolean,
  account: Account,
  onAccepted: () => void,
) {
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [activeAction, setActiveAction] = useState("");
  const [error, setError] = useState("");
  const [acceptedTeam, setAcceptedTeam] = useState("");
  const mounted = useRef(false);
  const pending = useRef(false);
  const { id: accountId, origin } = account;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const refresh = useCallback(async () => {
    if (!enabled || pending.current) return;
    pending.current = true;
    setActiveAction("refresh");
    setError("");
    try {
      const value: Inbox = await api("team-invitations", undefined, {
        "X-R0-Account-Id": accountId,
        "X-R0-Cloud-Origin": origin,
      });
      if (mounted.current) setInbox(value);
    } catch (reason) {
      if (mounted.current) {
        setInbox(null);
        setError(errorText(reason));
      }
    } finally {
      pending.current = false;
      if (mounted.current) setActiveAction("");
    }
  }, [accountId, api, enabled, origin]);

  useEffect(() => {
    if (!enabled) return;
    void refresh();
    const onFocus = () => void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 60_000);
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [enabled, refresh]);

  async function accept(invitationId: string) {
    if (!enabled || pending.current) return;
    pending.current = true;
    setActiveAction(invitationId);
    setError("");
    setAcceptedTeam("");
    try {
      const { team_id }: { team_id: string } = await api(
        `team-invitations/${invitationId}/accept`,
        {
          account_id: accountId,
          origin,
        },
      );
      if (!mounted.current) return;
      setInbox(
        (previous) =>
          previous && {
            ...previous,
            invitations: previous.invitations.filter(
              (invitation) => invitation.id !== invitationId,
            ),
          },
      );
      setAcceptedTeam(team_id);
      onAccepted();
    } catch (reason) {
      if (mounted.current) setError(errorText(reason));
    } finally {
      pending.current = false;
      if (mounted.current) setActiveAction("");
    }
  }

  return { inbox, activeAction, error, acceptedTeam, refresh, accept };
}

export default function TeamInvitations({
  messages,
  onOpenTeam,
}: {
  messages: ReturnType<typeof useTeamInvitations>;
  onOpenTeam: (teamId: string) => void;
}) {
  const { inbox, activeAction, error, acceptedTeam, refresh, accept } = messages;
  return (
    <section className="panel team-inbox" aria-labelledby="team-invitations-title">
      <div className="team-inbox__header">
        <h2 id="team-invitations-title">{tr("团队邀请")}</h2>
        <button
          className="secondary"
          type="button"
          disabled={!!activeAction}
          onClick={() => void refresh()}
        >
          <RefreshCw size={16} aria-hidden="true" /> {tr("刷新")}
        </button>
      </div>
      {error && (
        <p className="team-inbox__error" role="alert">
          {tr(error)}
        </p>
      )}
      {acceptedTeam && (
        <div className="team-inbox__success">
          <span role="status">
            <CheckCircle2 size={17} aria-hidden="true" />
            {tr("已加入团队。")}
          </span>
          <button className="secondary" type="button" onClick={() => onOpenTeam(acceptedTeam)}>
            {tr("查看团队环境")} <ArrowRight size={15} aria-hidden="true" />
          </button>
        </div>
      )}
      {!inbox && activeAction === "refresh" && (
        <p className="team-inbox__empty" role="status">
          <LoaderCircle size={19} aria-hidden="true" />
          {tr("正在读取…")}
        </p>
      )}
      {!!inbox?.invitations.length && (
        <ul className="team-inbox__list">
          {inbox.invitations.map((invitation) => (
            <li key={invitation.id}>
              <span className="team-inbox__icon">
                <UsersRound size={20} aria-hidden="true" />
              </span>
              <div className="team-inbox__details">
                <strong>{invitation.team_name}</strong>
                <span>{tr("{0} 邀请你加入团队", invitation.inviter_name)}</span>
                <span>
                  {tr("收到时间 {0}", showDate(invitation.invited_at))} ·{" "}
                  {tr("有效至 {0}", showDate(invitation.expires_at))}
                </span>
              </div>
              <button
                className="primary team-inbox__accept"
                type="button"
                disabled={!!activeAction}
                onClick={() => void accept(invitation.id)}
              >
                {tr(activeAction === invitation.id ? "处理中…" : "接受邀请")}
              </button>
            </li>
          ))}
        </ul>
      )}
      {inbox && !inbox.invitations.length && !acceptedTeam && (
        <p className="team-inbox__empty">
          <Bell size={22} aria-hidden="true" />
          {tr("暂无待处理的团队邀请")}
        </p>
      )}
    </section>
  );
}
