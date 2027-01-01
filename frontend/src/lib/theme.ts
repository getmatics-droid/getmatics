/*
 * Light / dark / system theme. Stored per browser; "system" follows the OS. The choice is
 * applied as data-theme on <html>, before first paint, by the inline script in layout.tsx.
 */

export type Theme = "system" | "light" | "dark";
export const THEME_KEY = "gm-theme";

export function getTheme(): Theme {
  if (typeof window === "undefined") return "system";
  const t = localStorage.getItem(THEME_KEY);
  return t === "light" || t === "dark" ? t : "system";
}

export function setTheme(t: Theme) {
  if (t === "system") {
    localStorage.removeItem(THEME_KEY);
    document.documentElement.removeAttribute("data-theme");
  } else {
    localStorage.setItem(THEME_KEY, t);
    document.documentElement.setAttribute("data-theme", t);
  }
}

/** Runs in <head> before the page paints, so a forced theme never flashes. */
export const THEME_SCRIPT = `try{var t=localStorage.getItem("${THEME_KEY}");if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}`;
