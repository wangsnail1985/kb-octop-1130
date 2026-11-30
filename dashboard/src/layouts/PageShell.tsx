import type { ReactNode } from "react";
import { Button, Dropdown, Typography } from "antd";
import { LogOut, UserRound } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { clearAuthToken } from "../api/request";
import { useCurrentUser } from "../hooks/useCurrentUser";
import styles from "./PageShell.module.less";

/**
 * Minimal page shell: title header + current-user menu, no product chrome.
 * Preserves the Octop PageShell prop surface the ported pages rely on.
 */
export default function PageShell({
  title,
  subtitle,
  actions,
  tabs,
  fill,
  children,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  tabs?: ReactNode;
  fill?: boolean;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const user = useCurrentUser();
  const logout = () => {
    clearAuthToken();
    navigate("/login", { replace: true });
  };

  return (
    <div className={styles.pageShell} style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          padding: "14px 24px",
          background: "var(--ant-color-bg-container)",
          color: "var(--ant-color-text)",
          borderBottom: "1px solid var(--ant-color-border-secondary)",
          flexShrink: 0,
        }}
      >
        <div style={{ display: "flex", alignItems: "baseline", gap: 10, minWidth: 0 }}>
          <Typography.Title level={4} style={{ margin: 0 }}>
            {title}
          </Typography.Title>
          {subtitle ? (
            <Typography.Text type="secondary" style={{ fontSize: 13 }}>
              {subtitle}
            </Typography.Text>
          ) : null}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexShrink: 0 }}>
          {actions}
          <Dropdown
            menu={{
              items: [
                {
                  key: "logout",
                  icon: <LogOut size={14} />,
                  label: t("auth.logout", "退出登录"),
                  onClick: logout,
                },
              ],
            }}
          >
            <Button type="text" icon={<UserRound size={15} />}>
              {user?.name || user?.username || ""}
            </Button>
          </Dropdown>
        </div>
      </div>
      {tabs ? (
        <div style={{ flexShrink: 0, padding: "8px 24px 0" }}>{tabs}</div>
      ) : null}
      <div
        style={{
          flex: 1,
          minHeight: 0,
          display: "flex",
          flexDirection: "column",
          padding: fill ? "16px 24px 24px" : 0,
          overflow: fill ? "hidden" : "auto",
        }}
      >
        {children}
      </div>
    </div>
  );
}
