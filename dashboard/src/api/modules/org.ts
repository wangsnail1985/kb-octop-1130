/** Organization picker endpoints for the header school/department selects. */

import { request } from "../request";

export interface OrgSchool {
  school_id: string;
  name: string;
}

export interface OrgDepartment {
  dept_id: string;
  name: string;
}

export const orgApi = {
  schools: () => request<OrgSchool[]>("/org/schools"),
  departments: (schoolId?: string) =>
    request<OrgDepartment[]>(
      `/org/departments${schoolId ? `?school_id=${encodeURIComponent(schoolId)}` : ""}`,
    ),
};
