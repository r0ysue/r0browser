import React, { useSyncExternalStore } from "react";
import translations from "./translations";
type Language = "zh-CN" | "en";
type Preference = Language | "auto";
const detect = (value: string): Language => (value.toLowerCase().startsWith("zh") ? "zh-CN" : "en");
let systemLanguage = detect(navigator.language);
let preference: Preference = "auto";
try {
  const saved = localStorage.getItem("r0-manager-language");
  if (saved === "zh-CN" || saved === "en") preference = saved;
} catch {}
let language: Language = preference === "auto" ? systemLanguage : preference;
const listeners = new Set<() => void>();
function publish() {
  language = preference === "auto" ? systemLanguage : preference;
  document.documentElement.lang = language;
  document.title = language === "en" ? "R0Browser · Browser Manager" : "R0Browser · 浏览器管理器";
  listeners.forEach((fn) => fn());
}
export async function initializeLanguage() {
  try {
    const response = await fetch("/api/locale", { signal: AbortSignal.timeout(2000) });
    if (response.ok) {
      const data = await response.json();
      systemLanguage = detect(data.language);
    }
  } catch {}
  publish();
}
export function useLanguage() {
  return useSyncExternalStore(
    (fn) => {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    () => language + ":" + preference,
  );
}
export function dateLocale() {
  return language === "en" ? "en-US" : "zh-CN";
}
export function t(input: string | undefined | null, ...args: unknown[]): string {
  const value = input ?? "";
  const text = language === "en" ? (translations[value] ?? value) : value;
  return text.replace(/\{(\d+)\}/g, (_, index) => String(args[Number(index)] ?? ""));
}
function select(value: Preference) {
  preference = value;
  try {
    localStorage.setItem("r0-manager-language", value);
  } catch {}
  publish();
}
window.addEventListener("storage", (event) => {
  if (event.key === "r0-manager-language") {
    preference = event.newValue === "en" || event.newValue === "zh-CN" ? event.newValue : "auto";
    publish();
  }
});
export function LanguageSwitcher() {
  useLanguage();
  return (
    <select
      className="language-switcher"
      aria-label={t("界面语言")}
      value={preference}
      onChange={(event) => select(event.target.value as Preference)}
    >
      <option value="auto">{t("跟随系统")}</option>
      <option value="zh-CN">简体中文</option>
      <option value="en">English</option>
    </select>
  );
}
