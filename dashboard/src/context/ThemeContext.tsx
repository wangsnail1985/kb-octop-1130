import { createContext, useContext, useMemo, type ReactNode } from "react";

type ThemeMode = "light" | "dark" | "auto";

const ThemeContext = createContext<{ theme: ThemeMode; mode: ThemeMode; resolved: "light" | "dark" }>({
  theme: "auto",
  mode: "auto",
  resolved: "light",
});

export function ThemeProvider({ children }: { children: ReactNode }) {
  const value = useMemo(() => {
    const dark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
    return {
      theme: "auto" as ThemeMode,
      mode: "auto" as ThemeMode,
      resolved: dark ? ("dark" as const) : ("light" as const),
    };
  }, []);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  return useContext(ThemeContext);
}
