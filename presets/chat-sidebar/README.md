# Conversation sidebar

This runnable preset composes the framework's public conversation surface, a
context meter and a message queue. It has no provider credentials or server.
The playground plays recorded text locally. Sending a question during a reply
queues it. Stopping leaves the draft and remaining queue intact. A reload
clears the session. The inventory module is an illustrative host.

From the repository root with the workspace dependencies installed, run

```sh
npx --no-install vite presets/chat-sidebar --host 127.0.0.1
```

## Using the preset

Use `Sidebar.tsx` with `plan.json` in a React app on the matching framework
release. Import the app's normal contract tokens. The host chooses the
panel's placement, supplies localized labels and owns the state and transport.
Pass the controlled composer, messages, queue and context through props.
`demo.tsx`, its preview styles and `recorded.ts` are specific to the example.
The demo uses a schema validator to read complete local replies. A live
provider needs authenticated server calls, cancellation, persistence and
replay. A timer in a playground cannot provide those guarantees.

The plan comes from the same resolver used for app units. From the repository
root, regenerate it after changing the manifests.

```sh
terp unit resolve presets/chat-sidebar/units/*.json > presets/chat-sidebar/plan.json
```

The example omits the optional attachment because it lacks `files`. Review
`plan.omitted` and show those decisions in the host. Adding the missing
capability also requires registering the extension component. Supply a
different resolved plan and an `extensions` map for additional controls.
Unregistered placements fail visibly. The sample provider declares the
contract used to resolve the preset. The example alone does not establish
provider conformance.

## Verification

With Chromium installed for Playwright, run

```sh
npx --no-install tsc -p presets/chat-sidebar
node presets/chat-sidebar/check.mjs
```

The browser checks the production build at three widths. They exercise
cancellation, resumption, order, removal, keyboard input, draft preservation,
a long token, newlines, scrolling and reload. The Python unit tests compare
the plan against its manifests. The React tests consume the same plan.
