import type { ReactNode } from "react";
import { Ticket } from "lucide-react";
import { dateLocale, t } from "./i18n";
import "./registration-trial.css";

export type RegistrationTrialEntitlement = {
  registration_trial?: boolean;
  active: boolean;
  launch_enabled?: boolean;
  expires_at: string;
  active_connections?: number;
  base_instances: number;
};

export function trialExpiry(value: string) {
  return new Date(value).toLocaleString(dateLocale(), {
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function RegistrationTrialNotice({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="registration-trial-notice">
      <span className="registration-trial-icon" aria-hidden="true">
        <Ticket size={22} />
      </span>
      <div>
        <strong>{title}</strong>
        {children}
      </div>
    </div>
  );
}

export function RegistrationTrialStatus({
  entitlement,
}: {
  entitlement: RegistrationTrialEntitlement;
}) {
  if (!entitlement.registration_trial) return null;
  const active = entitlement.active && entitlement.launch_enabled !== false;
  return (
    <RegistrationTrialNotice title={t(active ? "新人体验券生效中" : "新人体验券已结束")}>
      {active && typeof entitlement.active_connections === "number" && (
        <p>{t("在线连接 {0}/{1}", entitlement.active_connections, entitlement.base_instances)}</p>
      )}
      <p>{t("试用到期时间 {0}", trialExpiry(entitlement.expires_at))}</p>
    </RegistrationTrialNotice>
  );
}
