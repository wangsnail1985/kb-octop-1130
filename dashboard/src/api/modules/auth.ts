/** Session identity + dev/OIDC login helpers for school-kb. */

import { request } from "../request";

export interface KbDepartment {
  dept_id: string;
  name: string;
  school_id?: string;
  school_name?: string;
}

export interface KbUser {
  id: number;
  user_id?: number;
  username?: string;
  display_name?: string | null;
  locale?: string;
  sub: string;
  name: string;
  role: "system_admin" | "school_admin" | "dept_admin" | "dept_user";
  school_id: string;
  school_name?: string;
  departments: KbDepartment[];
  is_admin: boolean;
}

/** Page-shell compatible alias (KB page consumes this type). */
export type OctopUser = KbUser & {
  username: string;
  display_name: string | null;
  locale: string;
};

interface SessionResponse {
  token: string;
  user: KbUser;
}

export interface DevLoginBody {
  sub: string;
  name?: string;
  role: KbUser["role"];
  school_id?: string;
  school_name?: string;
  departments?: { dept_id: string; name: string; school_id?: string; school_name?: string }[];
}

export const authApi = {
  async mode(): Promise<{ oidc: boolean }> {
    return request<{ oidc: boolean }>("/auth/mode");
  },
  async devLogin(body: DevLoginBody): Promise<SessionResponse> {
    return request<SessionResponse>("/auth/dev-login", { method: "POST", body: JSON.stringify(body) });
  },
  async me(): Promise<KbUser> {
    return request<KbUser>("/auth/me");
  },
  async loginUrl(): Promise<{ url: string; state: string }> {
    return request<{ url: string; state: string }>("/auth/login-url");
  },
  async exchangeToken(token: string): Promise<SessionResponse> {
    return request<SessionResponse>("/auth/oidc/token", {
      method: "POST",
      body: JSON.stringify({ token }),
    });
  },
};
