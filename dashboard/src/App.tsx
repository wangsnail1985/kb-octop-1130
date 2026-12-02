import { useCallback, useEffect, useMemo, useState } from "react";
import { App as AntdApp, ConfigProvider, theme as antdTheme } from "antd";
import zhCN from "antd/locale/zh_CN";
import enUS from "antd/locale/en_US";

/** Follow the OS/browser light-dark preference for the whole app shell. */
function usePreferredColorScheme(): "light" | "dark" {
  const [scheme, setScheme] = useState<"light" | "dark">(() =>
    window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light",
  );
  useEffect(() => {
    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!media) return;
    const onChange = (event: MediaQueryListEvent) =>
      setScheme(event.matches ? "dark" : "light");
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);
  // Keep the design tokens (--fn-*) in sync with the antd algorithm.
  useEffect(() => {
    document.documentElement.dataset.theme = scheme;
  }, [scheme]);
  return scheme;
}
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { authApi, type SessionUser } from "./api/modules/auth";
import { clearAuthToken, getAuthToken, UNAUTHORIZED_EVENT } from "./api/request";
import { CurrentUserProvider, useCurrentUser } from "./hooks/useCurrentUser";
import { ensureLocaleBundle, initI18n, resolveInitialLocale, type UiLocale } from "./i18n";
import KnowledgeBasesPage from "./pages/KnowledgeBases";
import LoginPage from "./pages/Login";

function useAuthBootstrap() {
  const [user, setUser] = useState<SessionUser | null>(null);
  const [ready, setReady] = useState(false);

  const load = useCallback(async () => {
    if (!getAuthToken()) {
      setUser(null);
      setReady(true);
      return;
    }
    try {
      const me = await authApi.me();
      setUser({
        ...me,
        id: me.id ?? me.user_id ?? 0,
        username: me.username || me.sub,
        display_name: me.display_name ?? me.name,
        locale: me.locale || "zh",
      });
    } catch {
      setUser(null);
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => {
    void load();
    const onUnauthorized = () => setUser(null);
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [load]);

  return { user, setUser, ready };
}

function Protected({ children }: { children: React.ReactNode }) {
  const user = useCurrentUser();
  const location = useLocation();
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}

export default function App() {
  const { user, setUser, ready } = useAuthBootstrap();
  const colorScheme = usePreferredColorScheme();
  const locale: UiLocale = useMemo(() => {
    const stored = resolveInitialLocale();
    void ensureLocaleBundle(stored);
    void initI18n();
    return stored;
  }, []);

  const compatUser = user
    ? {
        ...user,
        username: user.username || user.sub,
        display_name: user.display_name ?? user.name,
        locale: user.locale || locale,
      }
    : null;

  if (!ready) return null;

  return (
    <ConfigProvider
      locale={locale === "zh" ? zhCN : enUS}
      theme={{
        cssVar: true,
        algorithm:
          colorScheme === "dark" ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
      }}
    >
      <AntdApp>
        <CurrentUserProvider user={compatUser} setUser={setUser}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              path="/knowledge-bases"
              element={
                <Protected>
                  <KnowledgeBasesPage />
                </Protected>
              }
            />
            <Route path="*" element={<Navigate to="/knowledge-bases" replace />} />
          </Routes>
        </CurrentUserProvider>
      </AntdApp>
      </ConfigProvider>
  );
}

export { clearAuthToken };
