import { createContext, useContext } from "react";

export const InternationalRegion = createContext(false);

export function useInternational() {
  return useContext(InternationalRegion);
}

export function useWebsite() {
  return useInternational() ? "https://global.r0browser.com" : "https://www.r0browser.com";
}
