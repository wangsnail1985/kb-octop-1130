/** Organization picker endpoints for the header company/department selects. */

import { request } from "../request";

export interface OrgCompany {
  company_id: string;
  name: string;
}

export interface OrgDepartment {
  dept_id: string;
  name: string;
}

export const orgApi = {
  companies: () => request<OrgCompany[]>("/org/companies"),
  departments: (companyId?: string) =>
    request<OrgDepartment[]>(
      `/org/departments${companyId ? `?company_id=${encodeURIComponent(companyId)}` : ""}`,
    ),
};
