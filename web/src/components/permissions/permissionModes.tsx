import type { IconName } from "../ui/Icon";

/** Canonical icon for each permission mode, shared by Composer, Inspector, and Settings. */
export const PERMISSION_MODE_ICONS: Record<string, IconName> = {
  default: "shield",
  acceptEdits: "edit",
  auto: "eye",
  bypass: "alert",
  plan: "compass",
};

export function permissionModeIconName(mode: string): IconName {
  return PERMISSION_MODE_ICONS[mode] ?? "shield";
}
