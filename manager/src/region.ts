import { createContext, useContext } from "react";

export const InternationalRegion = createContext(true);

export function useInternational() {
  return useContext(InternationalRegion);
}

export function useWebsite() {
  return useInternational() ? "https://www.r0browser.dev" : "https://www.r0browser.com";
}
