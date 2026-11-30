import { useCallback, useSyncExternalStore } from "react";

/**
 * Whether a media query matches. Renders `serverValue` on the server and during hydration,
 * then follows the real query, so server and client markup always agree.
 */
export function useMediaQuery(query: string, serverValue = false) {
  const subscribe = useCallback(
    (onChange: () => void) => {
      const list = window.matchMedia(query);
      list.addEventListener("change", onChange);
      return () => list.removeEventListener("change", onChange);
    },
    [query],
  );
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(query).matches,
    () => serverValue,
  );
}
