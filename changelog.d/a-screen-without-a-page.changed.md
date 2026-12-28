**A slow screen without a page component is no longer replaced by an error in production.** Every screen
renders a page component such as `Page`, and the router refused one that had none after two seconds. It
could not tell a missing page from a slow answer, so a screen that showed "loading", or a good error
message, without a page around it disappeared in front of the person who used it. A production build now
shows it as it is. Development still refuses it after two seconds, and `terp verify --profile full` is
still red on a screen that never shows a page. It answers a screen's requests at once and without an error, so it does
not see a loading or error state that has no page around it: put the page around those too
(`terp guide frontend`). Who may open a screen never depended on this check (ADR 0059).
