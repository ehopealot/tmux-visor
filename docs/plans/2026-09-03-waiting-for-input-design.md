# Waiting-for-input notifications design

## Goal

Let a Pi sub-session notify tmux-visor that it is waiting for an operator. Both
standalone `tv` and Pi's `/tv` session picker show the pending notification
until the operator explicitly switches to that session.

## Shared state

A tmux session user option is the shared, session-scoped source of truth:

```text
@tmux_visor_waiting = 1
```

Pi sets the option on its current tmux session through a model-callable tool.
Both viewers include the option in their normal tmux session queries. Clearing
the option removes the notification. This keeps state with tmux's session
lifecycle and avoids a daemon, socket, or temporary-file cleanup protocol.

## Standalone `tv` behavior

`tv` adds a `waiting` property to each discovered session and blue waiting
colors to its palette. On its existing 400 ms refresh loop, an unfocused
waiting session alternates between drawing and omitting both its blue preview
outline and blue session-list/menu-row treatment. A selected waiting session
keeps its normal selection preview outline, but its session-list/menu row still
alternates blue and normal selected styling so the operator can see that it is
waiting. Focus never clears shared state.

When Enter activates the selected session, `tv` clears that session's tmux
option before returning the existing attach/switch action. If focus moves away
without Enter, the waiting notification remains and blinking resumes.

## Pi `/tv` behavior

The Pi extension replaces its static `SelectList` picker with a small custom
picker component that refreshes tmux session data while open and requests a
render on the blink cadence. An unfocused waiting row alternates a blue visual
marker/style. The focused row retains the ordinary selection style and hides
its waiting animation without clearing the flag. Enter clears the selected
session's option, then runs the existing `tmux switch-client` command.

## Pi model tool

The extension registers a focused tool (named for tmux-visor waiting state)
that verifies Pi is running in tmux, obtains its current session, and sets
`@tmux_visor_waiting` to `1` on it. The tool returns a concise confirmation and
prompt guidance telling the model to use it only when it needs operator input.

## Error handling and tests

All tmux command failures remain user-visible rather than silently losing
state. Python unit tests cover parsing the tmux option, waiting-border
selection precedence, and the clear command. TypeScript tests or testable
helpers cover session parsing/state commands and picker lifecycle behavior as
supported by Pi's extension test environment. Manual integration checks cover
cross-process signaling, blink suppression on focus, Enter clearing, and
resource cleanup when `/tv` closes.
