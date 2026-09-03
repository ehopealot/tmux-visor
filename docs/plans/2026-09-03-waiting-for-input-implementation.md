# Waiting-for-Input Notifications Implementation Plan

> **REQUIRED SUB-SKILL:** Use the executing-plans skill to implement this plan task-by-task.

**Goal:** Let Pi mark its tmux session as waiting for operator input, then show and clear that state in standalone `tv` and Pi's `/tv` picker.

**Architecture:** A tmux session user option named `@tmux_visor_waiting` is the shared source of truth. The Python dashboard reads it during its existing pane poll and blinks both an unfocused preview border and session-list row. The Pi extension registers a model tool to set it and replaces the static picker with a refreshable component that blinks waiting rows, clears the option on Enter, and disposes its timer on close.

**Tech Stack:** Python 3.13 `unittest` and curses stubs; tmux 3.5 session options; TypeScript with the Node 24 test runner; Pi Extension API and `@earendil-works/pi-tui`.

---

### Task 1: Add tmux waiting state to the standalone session model

**Files:**
- Modify: `tmux_visor.py:20-177`
- Test: `tests/test_tmux_visor.py:47-113`

**Step 1: Write the failing test**

Add a parsing test for a seven-field pane row with a final waiting value of `1`, and a command test for this exact unsetting argv:

```python
['tmux', 'set-option', '-u', '-t', 'review', '@tmux_visor_waiting']
```

Update the existing load test to expect the extended `PANE_FORMAT`.

**Step 2: Run the test to verify it fails**

```bash
cd /home/baxter_robots/tmux-visor/.worktrees/waiting-input-notifications
PYTHONPATH=. python3 tests/test_tmux_visor.py -v
```

Expected: the parser rejects seven fields and `clear_waiting_command` is absent.

**Step 3: Write the minimal implementation**

Define `WAITING_OPTION`, append `#{@tmux_visor_waiting}` to `PANE_FORMAT`, add `waiting: bool = False` as the final `Session` field, parse the final option as a boolean, and add `clear_waiting_command(session)` using `tmux set-option -u`.

**Step 4: Run the test to verify it passes**

Run the same Python command and expect all tests to pass.

**Step 5: Commit**

```bash
git add tmux_visor.py tests/test_tmux_visor.py
git commit -m 'feat: read tmux waiting state'
```

### Task 2: Blink the standalone list row and preview outline, then clear on Enter

**Files:**
- Modify: `tmux_visor.py:34-82, 338-489, 572-620`
- Test: `tests/test_tmux_visor.py:240-340`

**Step 1: Write failing tests**

Use the existing `Screen` stub plus a synthetic `Palette` with distinct selected and waiting pairs. Add tests showing that:

- an unselected waiting session at a visible blink frame gets a blue menu/list row and blue preview box;
- the same session at a hidden frame has normal unselected rendering;
- a selected waiting session continues to blink in its list/menu row while its preview remains normally selected;
- dashboard Enter invokes the unset command before returning the selected waiting `Session`.

**Step 2: Run the test to verify it fails**

```bash
PYTHONPATH=. python3 tests/test_tmux_visor.py -v
```

Expected: draw functions do not accept blink state and Enter does not clear waiting state.

**Step 3: Write the minimal implementation**

Add a bright-blue `waiting` color pair. Derive `blink_on` from the existing `spin` and 400 ms refresh cadence. Pass it into `draw_session_list` and `draw_preview_column`. For an unfocused `session.waiting and blink_on`, style the full list/menu row blue and draw a blue border. At hidden frames use normal unselected rendering. A selected waiting session also alternates its list/menu row blue and normal selected styling, while its preview keeps the normal selected border. This visual state never mutates shared state.

On Enter, call `run_tmux(clear_waiting_command(session))` only when the selected session is waiting. If that fails, keep the dashboard open, show the existing error path, and do not attach.

**Step 4: Run the test to verify it passes**

Run the full Python test file and expect all tests to pass.

**Step 5: Commit**

```bash
git add tmux_visor.py tests/test_tmux_visor.py
git commit -m 'feat: blink waiting tmux sessions'
```

### Task 3: Add red tests for the Pi extension protocol and picker behavior

**Files:**
- Create: `/home/baxter_robots/.pi/agent/extensions/test/tmux-visor.test.ts`
- Modify: `/home/baxter_robots/.pi/agent/extensions/package.json:11`
- Test: `/home/baxter_robots/.pi/agent/extensions/test/tmux-visor.test.ts`

**Step 1: Write failing tests**

Create a fake `ExtensionAPI` that records registered tools and commands, plus a fake `pi.exec` that records tmux argv. Test all of these externally visible behaviors:

```typescript
// The waiting tool reads the current session then sets @tmux_visor_waiting to 1.
// parseSessions retains the fourth waiting field.
// An unfocused waiting picker row visibly blinks blue.
// A focused waiting row uses normal selection styling.
// Enter unsets waiting state before switch-client and picker disposal clears its interval.
```

Append this explicit file to the package `test` script.

**Step 2: Run the test to verify it fails**

```bash
cd /home/baxter_robots/.pi/agent/extensions
node --experimental-strip-types --test test/tmux-visor.test.ts
```

Expected: the waiting tool and the testable picker helpers do not exist.

**Step 3: Keep test seams meaningful**

Export only reusable helpers or component/model types, not test-only APIs. Faking Pi and TUI at their external API boundary is necessary and verifies the real registration and tmux-command behavior.

**Step 4: Confirm the test stays meaningfully red**

Run the same command again before Task 4; correct harness errors first, but do not implement production behavior yet.

**Step 5: Commit the red test scaffold**

```bash
git add package.json test/tmux-visor.test.ts
git commit -m 'test: cover tmux visor extension waiting state'
```

### Task 4: Implement the Pi model tool and live `/tv` picker

**Files:**
- Modify: `/home/baxter_robots/.pi/agent/extensions/tmux-visor.ts`
- Modify: `/home/baxter_robots/.pi/agent/extensions/package.json`
- Modify: `/home/baxter_robots/.pi/agent/extensions/README.md`
- Test: `/home/baxter_robots/.pi/agent/extensions/test/tmux-visor.test.ts`

**Step 1: Implement tmux helpers and the tool**

Import `Type` from `typebox`. Extend `TmuxSession` and `parseSessions` for the waiting field returned by `tmux list-sessions -F`. Factor current-session lookup, mark-waiting, and clear-waiting into helpers that use `pi.exec` argv arrays, never shell interpolation.

Register `tmux_visor_wait_for_input` with `Type.Object({})`, a concise prompt snippet, and a guideline naming that tool explicitly. It sets the option on Pi's current tmux session, returns a confirmation, throws on tmux failure, and returns `terminate: true` so a final waiting callback yields to the operator.

**Step 2: Replace the static picker**

Implement a small component that owns sessions, selection-by-name, blink phase, an in-flight refresh guard, and its interval. Use the injected keybinding manager for selection, confirmation, and cancellation. Poll on the existing 400 ms cadence while open, preserving the selected name as sessions change and requesting renders after a refresh or blink tick.

Render a raw bright-blue ANSI row or marker only for an unfocused waiting session during a visible blink frame. A focused waiting row uses ordinary accent/selection styling and suppresses the blink without clearing the option. Enter disposes the picker, unsets the chosen session option, then runs the existing `tmux switch-client` command. If unsetting fails, notify and do not switch. Enclose `ctx.ui.custom()` in `try/finally` so Escape, errors, and selection all dispose the interval exactly once.

**Step 3: Update package tests and documentation**

Add the test file to `npm test`. Update the extension README with the `/tv` waiting animation and model-callable waiting tool, including the tmux requirement.

**Step 4: Run checks to verify green**

```bash
cd /home/baxter_robots/.pi/agent/extensions
npm test
npm run check
```

Expected: existing tests plus the tmux-visor tests pass and all extensions syntax-check.

**Step 5: Commit**

```bash
git add tmux-visor.ts package.json README.md test/tmux-visor.test.ts
git commit -m 'feat: signal Pi sessions waiting for input'
```

### Task 5: Verify shared state and final integration

**Files:**
- Verify only; no planned source changes.

**Step 1: Verify tmux option semantics**

Use a temporary `tmux -L` server. Confirm `list-panes -a -F '#{session_name}\t#{@tmux_visor_waiting}'` changes from empty to `1` after set-option and back to empty after set-option `-u`.

**Step 2: Run all automated checks**

```bash
cd /home/baxter_robots/tmux-visor/.worktrees/waiting-input-notifications
PYTHONPATH=. python3 tests/test_tmux_visor.py -v

cd /home/baxter_robots/.pi/agent/extensions
npm test
npm run check
```

**Step 3: Perform interactive smoke checks**

Launch two tmux sessions and open `tv`. Mark one as waiting. Verify its full-screen menu/list row and preview outline blink blue together; focus suppresses both without clearing state; focus loss resumes both; Enter clears before attach. Reload Pi, verify `/tv` has the same focus and Enter behavior, then invoke `tmux_visor_wait_for_input` from Pi and confirm both viewers observe it.

**Step 4: Inspect changes and request review**

```bash
git -C /home/baxter_robots/tmux-visor/.worktrees/waiting-input-notifications diff --check
git -C /home/baxter_robots/.pi/agent/extensions diff --check
```

Commit only relevant fixes and request review before integration.
