import { useHref, useLinkClickHandler } from "react-router";

// Tokiwagi's link components render anchors and let the app handle routing.
export function useAppLink(to: string) {
  return { href: useHref(to), onClick: useLinkClickHandler<HTMLAnchorElement>(to) };
}
