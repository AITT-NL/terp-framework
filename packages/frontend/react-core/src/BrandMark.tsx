import type { ReactNode } from "react";
import { TerpMark } from "./icons";

/** The adjacent product name labels the mark in the shell and on sign-in. */
export function brandMark(path: string | undefined) {
  return path === undefined ? undefined : <img src={path} alt="" />;
}

/** The signed-out view can reuse a local asset without mounting a signed-in app component. */
export function signInMark(path: string | undefined, document: Document) {
  if (!path) return undefined;
  try {
    const url = new URL(path, document.baseURI);
    if ((url.protocol === "https:" || url.protocol === "http:") &&
        url.origin === document.location.origin && !url.username && !url.password) {
      return brandMark(url.href);
    }
  } catch {
    // An unusable asset falls back to the built-in mark.
  }
  return undefined;
}

export function BrandMark({ logo, logoDark }: { logo?: ReactNode; logoDark?: ReactNode }) {
  const mark = logo ?? <TerpMark />;
  return (
    <span data-terp="appshell-mark">
      {logoDark === undefined ? mark : (
        <>
          <span data-appearance="light">{mark}</span>
          <span data-appearance="dark">{logoDark}</span>
        </>
      )}
    </span>
  );
}
