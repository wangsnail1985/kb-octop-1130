import cx from "classnames";

import { KB_EMPTY_MASCOT_SRC } from "../../assets/mascot";
import styles from "./EmptyState.module.less";

interface KbEmptyMascotProps {
  className?: string;
  /** Square edge in px; default 160. */
  size?: number;
}

/**
 * Shared empty-state mascot image with fixed sizing.
 * Use inside custom empty UIs or pass as ``EmptyState`` icon /
 * antd ``Empty`` ``image``.
 */
export function KbEmptyMascot({
  className,
  size = 160,
}: KbEmptyMascotProps) {
  return (
    <img
      src={KB_EMPTY_MASCOT_SRC}
      alt=""
      draggable={false}
      className={cx(styles.mascot, className)}
      style={size === 160 ? undefined : { width: size, height: size }}
    />
  );
}
