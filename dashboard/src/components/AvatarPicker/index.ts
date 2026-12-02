export type { AvatarPreset, AvatarPresetCatalog } from "./types";
export { ResourceAvatar, resolveAvatarPreset } from "./ResourceAvatar";
export { ResourceAvatarPicker } from "./ResourceAvatarPicker";
export { default as avatarPickerStyles } from "./AvatarPicker.module.less";
export {
  AVATAR_ACCEPT,
  AVATAR_MAX_BYTES,
  pickImageFile,
  validateAvatarFile,
} from "./validate";
export { isUploadedAvatarUrl } from "./url";
export { KNOWLEDGE_AVATAR_PRESETS } from "./presets/knowledge";
