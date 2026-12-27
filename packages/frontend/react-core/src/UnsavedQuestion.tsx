import { useBlocker } from "@tanstack/react-router";
import type { ShouldBlockFn } from "@tanstack/react-router";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { ConfirmDialog } from "./ConfirmDialog";
import { useScreenEnds } from "./TerpProvider";
import { useStrings } from "./uiText";

/**
 * Asks before the person leaves a page on which they typed something that is not saved.
 *
 * Inside the app the question is a dialog of ours. For closing or reloading the tab it is the
 * browser's own, whose words nobody can choose. A component of its own, because it needs the
 * router and a page without unsaved work does not.
 */
export function UnsavedQuestion({ unsaved, saving }: { unsaved: boolean; saving: boolean }) {
  const strings = useStrings();
  const screenEnds = useScreenEnds();
  const [answer, setAnswer] = useState<((leave: boolean) => void) | null>(null);

  // An app may end `saving` and move on in one step, before this renders or from an effect of its
  // own after it. So after a save the page only asks again from the next turn on, when a good one
  // has moved on.
  const state = useRef<"free" | "saving" | "saved" | "held">("free");
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // A layout effect, because React keeps the page they left, hidden, while the code of the next one
  // loads, and ends only the layout effects of what it hides.
  useLayoutEffect(() => {
    if (saving) state.current = "saving";
    else if (!unsaved) state.current = "free";
    else state.current = state.current === "saving" ? "saved" : "held";
    return () => {
      clearTimeout(timer.current);
      if (state.current !== "saving") state.current = "free";
    };
  }, [unsaved, saving]);
  // Not in the layout effect: a browser may end the turn between that one and the app's own effect.
  // This one runs together with the app's.
  useEffect(() => {
    if (state.current === "saved") timer.current = setTimeout(() => { state.current = "held"; }, 0);
  }, [unsaved, saving]);
  const asks = useCallback(() => state.current === "held" && !screenEnds(), [screenEnds]);

  const shouldBlockFn = useCallback<ShouldBlockFn>(
    ({ current, next }) => {
      if (!asks() || current.pathname === next.pathname) {
        // They came back by themselves, with Forward after Back, so there is nothing left to ask.
        setAnswer(null);
        return false;
      }
      return new Promise<boolean>((resolve) => {
        setAnswer(() => (leave: boolean) => {
          setAnswer(null);
          resolve(!leave);
        });
      });
    },
    [asks],
  );
  useBlocker({ shouldBlockFn, enableBeforeUnload: asks });

  return (
    <ConfirmDialog
      open={answer !== null}
      onOpenChange={() => answer?.(false)}
      onConfirm={() => answer?.(true)}
      title={strings.unsavedTitle}
      description={strings.unsavedDescription}
      confirmLabel={strings.unsavedLeave}
      cancelLabel={strings.unsavedStay}
      destructive
    />
  );
}
