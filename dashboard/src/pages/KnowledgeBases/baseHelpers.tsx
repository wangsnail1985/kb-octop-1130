/**
 * Pure helpers for the knowledge-base page: view preferences, permissions,
 * file-name formatting and the shared document icon.
 *
 * Kept out of `index.tsx` so the page component holds only state and JSX.
 */

import { Folder } from "lucide-react";
import type { TreeDataNode } from "antd";

import type { KnowledgeBase, KnowledgeDocument } from "../../api/modules/knowledgeBases";
import type { SessionUser } from "../../api/modules/auth";
import { fileTreeIconSpec } from "../../utils/fileTreeIcon";
import styles from "./index.module.less";

export type DocsViewMode = "card" | "table";

const DOCS_VIEW_STORAGE_KEY = "school-kb:knowledge-bases-docs-view";

export { DOCS_VIEW_STORAGE_KEY };

export const BASE_DOCUMENT_TYPES =
  ".md,.markdown,.txt,.rst,.html,.htm,.json,.jsonl,.yaml,.yml,.csv,.tsv,.pdf,.doc,.wps,.docx,.pptx,.xls,.xlsx,.xlsm";
export const OCR_DOCUMENT_TYPES = ".png,.jpg,.jpeg,.webp";

export function loadDocsViewMode(): DocsViewMode {
  const stored = localStorage.getItem(DOCS_VIEW_STORAGE_KEY);
  return stored === "table" ? "table" : "card";
}

export function documentStatusColor(status: KnowledgeDocument["status"]) {
  if (status === "ready") return "success";
  if (status === "failed") return "error";
  if (status === "processing") return "processing";
  return "default";
}

export function fileExtensionLabel(filename: string): string {
  const ext = filename.includes(".")
    ? filename.slice(filename.lastIndexOf(".") + 1)
    : "";
  return ext.trim().toUpperCase().slice(0, 5);
}

/** Match ``<input accept>`` extension tokens (e.g. ``.pdf,.docx``). */
export function fileMatchesAccept(file: File, acceptCsv: string): boolean {
  const tokens = acceptCsv
    .split(",")
    .map((token) => token.trim().toLowerCase())
    .filter(Boolean);
  if (tokens.length === 0) return true;
  const name = file.name.toLowerCase();
  return tokens.some((token) =>
    token.startsWith(".") ? name.endsWith(token) : false,
  );
}

export function canManageKnowledgeBase(
  base: Pick<KnowledgeBase, "owner_user_id" | "scope" | "school_id" | "department_id">,
  user: SessionUser | null,
): boolean {
  if (!user) return false;
  if (user.role === "system_admin") return true;
  if (base.owner_user_id === user.id) return true;
  if (
    user.role === "school_admin" &&
    base.scope === "school" &&
    base.school_id &&
    base.school_id === user.school_id
  ) {
    return true;
  }
  if (
    user.role === "dept_admin" &&
    base.scope === "department" &&
    base.department_id &&
    (user.departments ?? []).some((d) => d.dept_id === base.department_id)
  ) {
    return true;
  }
  return false;
}

export function isKnowledgeOwner(
  base: Pick<KnowledgeBase, "owner_user_id">,
  user: SessionUser | null,
): boolean {
  return Boolean(user && base.owner_user_id === user.id);
}

export function formatKnowledgeOwner(
  base: Pick<
    KnowledgeBase,
    "owner_display_name" | "owner_username" | "owner_user_id"
  >,
): string {
  const displayName = base.owner_display_name?.trim() || "";
  const username = base.owner_username?.trim() || "";
  return displayName || username || String(base.owner_user_id);
}

export const FOLDER_ICON_COLOR = "#d97706";

export type DocTreeNode = TreeDataNode & { path: string; isDir: boolean };
export type MoveTreeNode = TreeDataNode & { kbId: string; path: string };

export function DocumentFormatIcon({
  filename,
  size = 14,
  className,
  isDir = false,
}: {
  filename: string;
  size?: number;
  className?: string;
  isDir?: boolean;
}) {
  const { Icon, color } = isDir
    ? { Icon: Folder, color: FOLDER_ICON_COLOR }
    : fileTreeIconSpec(filename);
  return (
    <span
      className={className ?? styles.docFormatIcon}
      style={{ color, background: `${color}14` }}
      aria-hidden
    >
      <Icon size={size} strokeWidth={2} />
    </span>
  );
}
