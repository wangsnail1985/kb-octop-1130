import { request } from "../request";

export interface ServerTimezoneSettings {
  timezone: string;
}

/** Server-level settings the web client reads (timezone for datetime display). */
export const settingsApi = {
  timezone: () => request<ServerTimezoneSettings>("/settings/timezone"),
};
