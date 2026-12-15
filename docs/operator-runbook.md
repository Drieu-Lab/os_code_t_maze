# Operator runbook

How to run a training day on the T-maze rig, from switching it on to committing
the records, and what to do when something goes wrong. Written for the person at
the rig; no coding needed. Button and dialog names are quoted exactly as they
appear on screen.

- What each settings file does and which one wins when two disagree:
  [`config-reference.md`](config-reference.md).
- Every program and its command: [`../PROGRAMS.md`](../PROGRAMS.md).
- Words like *arm*, *Free Roam*, *bundle*, *gate*: [`glossary.md`](glossary.md).

**Dev only:** the [five pilot procedures](config-reference.md#five-pilot-procedures-dev-preparation-only)
are for preparation tests. Do not assign them on the live rig. The current
Rules dropdown omits them. For a cued pilot assignment, **Files** refuses
Arm; **Tab** ignores the assignment and runs its own settings.
When piloting, use the session notes to record actual chocolate sprinkles,
which return arms were blocked, and when that changed. The procedure
describes the intended setup; it cannot detect what was done.

If **Save rules** reports that `rules.json` changed, note your unsaved
edits, press **Reload rules.json**, then reapply only the changes you
still want. Save checks the file again after you confirm. If experimental
preparation reports a muted cue, check the selected tone or AM noise in
cue calibration and verify the sound on the empty rig before use.

## Before you start

**Dev only (WP-DC04):** the standard cued reward is now explicitly 70 µL
of 10% sucrose at center (365 ms with the supplied calibration). In Files,
a blank roster reward now uses that volume before the daily target. The
new [preparation checks](config-reference.md#experimental-preparation-in-dev-wp-dc04)
are not yet wired to Start. Do not rely on them for live training.

- The rig PC is on, the Due is plugged in, and the camera is powered.
- No rat is on the maze until the checklist says so.
- **Roster or reward-calibration changes come before the rat, not during.** Don't
  save Roster changes in the Records Manager, and don't run `reward_calibrate`,
  while a rat is on the maze. The rig reads both files when you arm Phase 3; a
  change after that blocks the next **Start session** until you re-arm (see the
  warnings table), and re-arming after a Stop restarts the trial sequence.
- Never use the legacy `maze_gui` window to give water during a session: the
  session does not count that water.

## Daily checklist

### 1. Start the rig

1. Open an **Anaconda Prompt**, then:
   ```
   conda activate drieu_t_maze
   cd C:\Users\Celine\Documents\git_repos\os_code_t_maze\host
   start_rig.bat
   ```
   (`start_rig.bat COM5` if the Due is on another port; COM3 is the Due's
   Programming port.)
2. Three windows open: **Rig Broker**, **Lick Tuner** and **T-Maze Experiment
   Control**.
   - "Experiment Control - broker not reachable": the broker did not start.
     Close everything and run `start_rig.bat` again.
   - "Experiment Control - settings files": a settings file could not be read.
     Each line says what the rig does instead. Fix the file (see "A settings
     file is broken" below) and restart, or carry on only if the fallback is
     acceptable for today.

### 2. Tracking (Setup tab -> Tracking)

1. Empty maze: **Grab background** (and **Save background...** if the maze or
   lighting changed).
2. **Load model...** for the rat model if it isn't loaded, then **Enable
   tracking**. Loading puts back the tracking settings the model was saved
   with. If you change a setting and want to keep it, **Save model...** again:
   it stores the settings as they are now. A message lists any outline setting
   (such as the threshold) that now differs from when the rat was registered;
   if tracking gets worse, register the rat again. A model you register and
   never save is not copied into the session folder.
3. Optional: **Track head (DLC-Live)** and **Use head for task (CoM fallback)**.
4. Leave the camera's **Load .pfs...** alone. It is locked while recording, and
   the rig works with its built-in camera settings.

### 3. Firmware mode (Rig view)

1. In the **Training mode** bar, click **Free Roam** and confirm. The label must
   read `Mode: Free Roam`.
2. Optional checks with no rat: fire a valve in **Solenoid test**, play a cue in
   **Audio cue test**.

### 4. Task setup (Task tab)

1. **Animal ID:** type the rat's id (an alias such as "Rat 600" is accepted).
2. **Controller:** pick the kind of session:
   - **Phase 3 Cued**: the cued left/right task.
   - **Rules Shaping**: the Phase 1 / 2a / 2b shaping rules.
   - **Free Recording**: the rat on the maze with no task. Camera, serial log and
     settings are recorded; nothing is armed and the rig gives no reward on
     its own, so give water with **Solenoid test** (each press is counted).
     Picking it disarms Phase 3 and the rules. Start needs `Mode: Free Roam`;
     the stage is `Free`; the summary lists the hand-given water and the
     notes only (ADR-0284). Nothing else to set on the Task tab: go to the
     Session panel.

   Before Start, switching controllers waits for the old controller to finish.
   If **Controller switch stopped** appears, the selection has not changed.
   Keep the rat off the maze, confirm silence, then use **Quit rig** and
   relaunch (step 9). Do not start another recording in that window.
3. **Phase 3 Cued:** check **Settings from** (next to Arm). It is on
   **Files** for every new rat, the normal case: the boxes then show, greyed,
   what the rat will get from `phase3.json`, its cued preset and its roster
   reward and side (labels say `from animals.json` / `from phase3.json`).
   Only the seed and **Probe this session** can be changed. To run this rat
   on other values, click **Tab**: the boxes start from what Files showed and
   can be edited, and the preset and the roster's reward and side are not used
   (no daily water target either). Under Tab a side button (FAST/HIGH = LEFT
   or RIGHT) must be selected; a rat with no side in the roster starts with
   none. The switch goes back to Files when the Animal ID changes and after
   each Stop (ADR-0279), and the Tab edits are lost: **type the Animal ID
   first, then flip to Tab.**

   Then read the blue preset line under the cue row. "Next arm: no preset
   (phase3.json)" is the normal Cohort 1 case. A rat with a cued preset shows
   its name, sound, probe and limit, and the Tone / AM noise badge says "will
   be set by preset ...". Under Tab it says the preset is not used. A line
   starting "⚠ Next arm will be refused" (or "⚠ Arm would be refused" in the
   sequence line) says what to fix. Then tick **Arm Phase 3**.
   - **Everything is fixed for the recording.** While armed or recording,
     every box, the switch, the seed, **Save to phase3 defaults** and
     **Reload** are greyed out, and the values taken at Arm hold until the
     recording ends: re-ticking Arm or a Restart inside the recording keeps
     them. To change a value: before Start, untick Arm, change it, tick Arm;
     after Start, Stop, change it, arm again and start a new session.
   - **Probe this session** starts at the rat's default: its preset's probe
     on/off if the preset sets one, else `phase3.json`'s
     (`sequence.probe_blocks.enabled`). Ticked means an unrewarded probe
     block (ADR-0276). It is read at Arm, greyed out while armed or
     recording, and goes back to the default when the Animal ID changes or a
     session stops (a Reload leaves it). The probe-start line says
     "Probe: off (Probe this session is not ticked)" or shows the drawn start
     trial.
   - Wrong tick? Before Start: untick Arm, change the tick, tick Arm. After
     Start it cannot change for that recording; Stop, change it, re-arm and
     start a new session if needed.
   - Once armed, the line says "Preset 'name' (applied at arm): ..." or
     "Preset: none (phase3.json)". If the preset is wrong, untick, fix the
     roster cell or the presets file, and tick again.
   - Unticking during a recording pauses the run; the line then says the
     preset is "kept for this recording". Re-ticking checks the preset again;
     if it is refused (for example after `phase3.json` was edited), the task
     stays off until you fix what the message names.
   - Read the red line under the controls, if there is one. It names any file
     that could not be read (`phase3.json`, `animals.json`,
     `reward_calibration.csv`) or a tone with no speaker calibration. Fix it
     before the rat goes in.
   - The reward box says where the reward comes from: `from animals.json`
     (the rat's roster entry) or `from phase3.json`, with the volume and
     valve time on the line beside it. Under Tab, pick **uL** or **Pulse
     (ms)**; only the chosen box is used.
   - Check the cap readout (`cap N normal trials / M min`).
   - **Save to phase3 defaults** (unarmed only) writes every box as shown,
     the reward (uL or ms) and the side to `host/phase3.json`, the defaults
     for every rat without a preset or roster value. It lists what will
     change and asks first. Under Files that list can include this rat's
     roster reward or preset values; cancel if you did not mean to make them
     everyone's default. A save changes a tracked file: tell the developer.
4. **Rules Shaping:** pick the **Phase:** profile, check **Settings from**
   (next to **Arm rules**), then tick **Arm rules**. Start needs the rules
   armed.
   - **Settings from** is on **Files** for every new rat, the normal case: the
     Rules editor shows, greyed, what the rat will get from `rules.json`, with
     the rat's roster reward in the **reward_ul** box (labelled `from
     animals.json`). To run this rat on other values without saving them,
     click **Tab**: the boxes start from what Files showed and can be edited,
     and the roster's reward is not used. Picking another phase or **Reload
     rules.json** under Tab keeps Tab and refills the boxes with that phase's
     file values. The switch goes back to Files when the Animal ID changes and
     after each Stop (ADR-0281): **type the Animal ID first, then flip to
     Tab.**
   - **Everything is fixed for the recording.** While armed or recording, the
     switch, the editor, **Phase**, **Save to rules.json** and **Reload
     rules.json** are greyed out, and the values taken at Arm hold until the
     recording ends: unticking and re-ticking Arm inside the recording keeps
     them. To change a value: before Start, untick Arm, change it, tick Arm;
     after Start, Stop and start a new session.
   - **Save to rules.json** writes what the editor shows (under Files that
     includes this rat's roster reward), lists every value that would change
     and asks first; cancel if you did not mean to make it everyone's default.
     A save changes a tracked file: tell the developer.
   - The line under **Arm rules** gives the reward, e.g. `Reward 70 uL =
     365 ms (roster, rat 600; ...)`. The volume is the rat's **reward (uL)** in
     the Records Manager's Roster tab; change it there, not in the profile.
   - An **orange** line means the reward is not the rat's roster volume: the
     rat has none (the dummy rat `000`, a blank box), so the profile's default
     is used. Fine for a test; for a real rat, set its volume in the Roster tab
     and re-arm.
   - If **Arm rules** unticks itself with "no measured curve", the **Reward**
     liquid (Session panel, step 5) has no calibration. Set it to the liquid in
     the reservoir (normally `10% sucrose`) and tick **Arm rules** again.
   - **Phase 1** gives one free reward per session, the first time the rat
     reaches the well after **Start session**. A rat already at the well gets
     it after it leaves the hub and comes back. The Stop summary lists it as
     "incl. 1 first-reward pulse".
   - Each shaping phase stops rewarding after **150 rewards or 45 minutes**
     from **Start session**, whichever comes first. The status line under
     **Arm rules** counts down (`cap: 87/150 · 22:10/45:00`). Lick top-ups
     and your **Solenoid test** presses are not counted. To change the limit
     for everyone, use the **Session limit** row in the Rules editor and
     **Save**; for this rat only, type it under **Tab**. It applies from the
     next Arm.

### 5. Session panel (Rig view, bottom right)

1. **Trainer:** your initials. **Reward:** the liquid in the reservoir
   (`10% sucrose` or `water`). The reward volume calculation uses this value.
2. Check the bold **Mode:** readout matches what you picked on the Task tab.
3. Check **Disk: ... GB free** is not red.

### 6. Run the session

1. Press **Start session** with the rat **off the maze**.
2. If no weight was entered today, a **Pre-session weight** box asks for it.
   Type the weight. Cancel asks "Start the session without a weight?". The
   session clock starts only after this box closes.
3. Wait for `ACTIVE <session id>`, check the ID and resolve any warnings in
   `[...]` before placing the rat on the maze. If Start is refused, keep the
   rat off the maze. **An armed task can still run without recording.**
   If the rat was already on the maze or the task may have run, disarm the
   task, remove the rat if present and **do not simply retry**. Note any
   possible trials and rewards in the rig log and review them with the session
   lead before preparing a fresh run. Activity can be missing from the record
   or carried into a retry; do not assume zero water.
4. **Notes...** for anything about this rat and session. **Rig note...** for
   things about the rig itself (see "Rig notes" below).
5. Give hand rewards from **Solenoid test** only after Start. From then until
   Stop, every press (any valve) is listed in the session's
   `task/manual_pulses_<id>.csv`, and reward-spout presses count as water.
   Presses before Start are in neither.
6. When the cap is reached the maze view shows `CAP REACHED` and the button
   turns into **STOP SESSION - cap reached**. The task stops cueing and
   rewarding on its own. In Rules Shaping this is the session limit (150
   rewards or 45 minutes): the last reward still gets its lick top-ups, then
   the rules stop and give nothing more, and the Rules tab line reads
   `CAP REACHED`. **Solenoid test** presses still give water.

### 7. Stop

1. Take the rat out, then press **Stop session** (or **STOP SESSION - cap
   reached**). Stop blocks automatic cues and rewards, finishes saving events
   already received, unticks Arm and waits for video to finish. The Phase 3
   results stay visible, read-only. Wait for **session ended**. If you see
   **Stop incomplete**, keep the rat off the maze and press Stop again.
   Start, Arm and **Solenoid test** are blocked until Stop finishes.
   If the warning persists, leave the window open and contact the session lead.
   If **CUE_OFF not sent** appears, keep the rat off the maze and check the
   broker connection. The rig retries even without tracking. **Arm Phase 3**
   is refused while the command still cannot be sent. Confirm the tone has
   actually stopped before preparing another session or quitting.
2. There is no summary pop-up. The water earned, the daily target and the
   supplement owed are written to `summary/session_summary_<id>.txt` in the
   session folder. They are also in the cap-reached note (for Rules Shaping,
   the water earned only).
3. Give the home-cage supplement and enter it in the Records Manager (step 9).

### 8. Next rat

- Change **Animal ID**.
- **Phase 3 Cued: arm again for every rat.** On the Task tab, check the
  settings before ticking **Arm Phase 3**. **Sequence seed** shows a new
  number at Stop, so the new session
  gets a new trial order (unless `phase3.json` pins the seed; then **New**
  draws one by hand). This gives the rat its own trial sequence, reward size, cue side and
  session cap. **Settings from** is back on Files and **Probe this session**
  back at the new rat's default; flip to Tab or change the tick again if this
  rat needs it. Check the red line, the reward box and the cap readout as in
  step 4.
- If you change the Animal ID after arming, untick and re-tick Arm for
  the new rat. Start refuses a mismatch ("Session - re-arm Phase 3 for this rat").
- Recording the *same* rat again (for example after a camera problem) also
  needs a new Arm after Stop. Each recording gets its own trial order and
  session limit, and **Probe this session** goes back to the rat's default.
  To give the rat less this time, flip **Settings from** to Tab, shorten
  the limit, then tick Arm. At Start a
  note on the timeline names the rat's earlier Phase 3 sessions today (since
  Experiment Control was opened), with their trials, task water and probe;
  each session's summary counts only its own water, so add the day's
  summaries together when you set the supplement.
- The **Restart** button during a recording starts the trial sequence again in
  a new file. If the session cap is on, a second pop-up asks what the cap
  does: **Yes** keeps counting (same clock from Start, same trials so far; the
  default), **No** gives the rat a fresh cap, trials and minutes, from that
  moment, **Cancel** does not restart. A fresh cap means the rat can earn up to
  twice its usual water in that recording. If the rat had already reached its
  cap, **Yes** leaves it reached: the new run stays silent and the "remove rat,
  Stop session" banner stays up. Either way, the cap note and the
  end-of-session summary count all the water the rat earned in the recording,
  before and after the Restart, so the supplement they give is right.
- Rules Shaping: Stop unticks **Arm rules**; tick it again **after** changing
  the Animal ID, so the reward is that rat's. **Settings from** is back on
  Files. Start refuses a rat the rules were not armed for ("Session - re-arm
  the rules for this rat").
- Repeat from step 5.

### 9. End of day

In Experiment Control, click **Quit rig (close all windows)** and confirm. This
stops any session, requests cue silence, and closes the broker and Lick Tuner.
The window's X also stops the session, but leaves the other two windows open.
If either shows **Stop incomplete**, the windows stay open. Keep the rat off
the maze and press **Stop** again. Wait for **session ended** before quitting
again. If Stop still fails, leave the windows open and contact the session lead.
If you see **Quit paused**, a cue may still be sounding, even before Start.
Keep the rat off the maze and leave the windows open for the automatic silence
retry. Changing controllers, arming and starting another recording are blocked.
Check the broker connection, confirm silence and try quitting again. If it
persists, contact the session lead. Relaunch before training.

Then open the **Records Manager** (`python -m tmaze.ui.records_manager`):

1. **Operator:** pick your initials (the list is `host/operators.json`).
2. **Daily entry** tab, for each rat: **Weight (g)**, **Bottle water (mL)**
   (water given outside the task only), **Supp. water (mL)** / **Supp. access
   (min)**, **Notes**, then **Save row**. Task and manual water (**Task mL**,
   **Man mL**) come from the sessions; don't type them.
3. **Fit pending sessions** (lines up video and Arduino clocks for new sessions).
4. **Generate files** (rebuilds the session list and the Excel workbooks).
5. **Integrity check**: read anything new.
6. **Commit records** (it saves only the records files and never pushes), then
   push them the same day, from an Anaconda Prompt:
   ```
   git -C C:\Users\Celine\Documents\git_repos\os_code_t_maze_resources push
   ```
7. Optional, overnight: **Run DLC**. It refuses to run while the rig GUI is open.

## Warnings and refusals

| You see | What to do |
|---|---|
| **Session - Phase 3 not armed** | Task tab, tick **Arm Phase 3**, press Start again. |
| **Session - rig not in Free Roam** | Rig view, click **Free Roam**, press Start again. |
| **Session - re-arm Phase 3 first** | `animals.json`, `reward_calibration.csv` or (for a rat with a cued preset) `phase3_presets.json` changed since you armed. Untick and re-tick **Arm Phase 3**, check the Pulse and cue side, press Start. |
| **Session - re-arm Phase 3 for this rat** | Phase 3 is still armed for another rat, or its reward was sized for another rat because the Animal ID changed after you ticked Arm (the message names both). Untick and re-tick **Arm Phase 3** (click **New** beside **Sequence seed** first if it has not changed since the last rat, as in step 8), press Start. The re-arm only takes effect with tracking on and the rig in Free Roam; turn them on first. If you just re-ticked it, wait a moment and press Start again. |
| **Session - Phase 3 re-arm not applied yet** | You re-ticked **Arm Phase 3**, but the fresh run has not begun. It begins once the task can run: usually tracking on and the rig in Free Roam; the Phase 3 status line names what is missing. Fix it, wait a moment, press Start again. |
| **Session - rules not armed** | Task tab, tick **Arm rules**, press Start again. For a recording with no rules, pick **Free Recording** instead. |
| **Session - re-arm the rules for this rat** | The rules were armed for another rat (the message names both). Untick and re-tick **Arm rules**, check the reward line, press Start. |
| **Session - re-arm the rules first** | `animals.json` or `reward_calibration.csv` changed since you armed the rules. Untick and re-tick **Arm rules**, check the reward line, press Start. |
| **Session - check failed** | The task tab hit an error while checking its settings (the message names the tab and the error). Untick and re-tick **Arm Phase 3** or **Arm rules**, press Start. If it shows again, stop and report it with the message text. |
| Session summary note: "the ... tab's task data could not be read" | The summary has no trials, task water or water target. Count the rewards by hand (the file in the session's `task` folder lists them) before setting the supplement, and report it. |
| **Arm rules** or **Arm Phase 3**: "no measured curve" | The **Reward** liquid has no calibration for that port. Set the Session panel's **Reward** to the liquid in the reservoir and arm again. |
| Phase 3 reward line: "The Reward field now says ..." | You changed the **Reward** liquid after arming; the reward still uses the liquid it was armed with. Untick and re-tick **Arm Phase 3** to size it again. |
| **Pre-session weight** | Enter today's weight, or confirm starting without one. |
| **Arm Phase 3**: "phase3.json could not be used" | A typo or unknown key in `host/phase3.json`. Fix it, press **Reload phase3.json**, arm again. |
| **Arm Phase 3**: "Rat ... task_preset cell ..." or "Preset '...' in ..." | The rat's cued preset can't be used (the message says why: unknown name, a setting a preset may not hold, a bad value, an uncalibrated tone, a blank cue side). Fix the rat's **cued preset** on the Records Manager's Roster tab or `host/phase3_presets.json` as it says, or clear the cell to run the rat on `phase3.json`, then arm again. |
| **Controller** / **Switch training mode**: "Stop the session first." | You tried to change the controller or the firmware mode mid-session. Stop first. |
| **Session - recording already exists** | Recording did **not** start. Leave the existing folder untouched, even if empty. If the rat was on the maze or activity was possible, follow step 6.3 before retrying. Otherwise keep the rat off the maze, check Animal ID, wait a second and press Start again. If this repeats, check the computer clock. |
| **Session - cannot create recording folders** | Recording did **not** start. Disarm any task and keep the rat off the maze. If the rat was on the maze or activity was possible, follow step 6.3. Leave partial folders untouched. Check **Storage...**, drive availability, free space and write access before preparing a new session. |
| **Storage**: "Can't change the recordings folder while a session is running." | Change it between sessions. |
| Camera: "The video writer has stopped - not recording." | Stop the session, restart Experiment Control. |
| Camera: "Stop the recording before loading a .pfs file." | Don't load camera settings while recording. |
| Status bar: `Broker disconnected, retrying...` | Usually recovers on its own in a few seconds. If not, see "The Due stops responding". |

## When something goes wrong

### The Due stops responding

- The **Rig Broker** window prints `DUE NOT RESPONDING ... will reopen` and
  reopens the port by itself. If the message keeps coming back, press the
  **RESET** button on the Due.
- If the Due reboots mid-session, Phase 3 recovers on its own; its status line
  shows `fw_reset:N` and the session notes record it. Mention it in **Notes...**.

### Red error badge

A red bar above the Experiment Control status bar ("! N rig problems ... - click
for details") means a background part of the rig reported an error and kept
running. Click it to see which part, how often and the last message. If it
happens during a session, the session's notes already record it. What to do:

| Part (in the details) | What to do |
|---|---|
| `phase3_reward_send`, `phase3_cue_send` | Commands are not reaching the Due: check the Rig Broker window (see "The Due stops responding"). Rewards that failed are not counted as water. |
| `firmware_txdrop` | The Due skipped some beam/lick/event lines. Finish the session and mention it with **Rig note...**. |
| `dlc_helper`, `dlc_head_file`, `dlc_submit` | Head tracking stopped; the task falls back to the body centre. Check the Tracking tab; restart DLC between sessions. |
| `camera_open`, `camera_grab` | Check the camera cable and the camera status line; a camera that won't open needs Experiment Control restarted (between sessions). |
| `video_sidecar`, `video_file`, `session_summary` | A file did not fully reach the disk (the end of the video, its per-frame CSV, or the summary). Check free disk space and note it with **Rig note...**. |
| `tracker`, `task_position`, `vision_actuation`, `track_subscriber`, `fast_view_subscriber` | A software fault. Finish the session, note it with **Rig note...**, and send the console window's `[rig error]` lines to whoever maintains the rig. |

**Clear** in the details window and Session Start both empty the badge, except
for parts that are still broken (DeepLabCut helper stopped, camera not open):
those stay red until they work again. See ADR-0255.

### Camera drops frames

The camera status line shows `src-drop`, `q-drop` and `net:` counts. If they
climb during a session, check the camera's network cable and finish the
session. Note it with **Rig note...**. Never run `dlc_offline` (**Run DLC**)
while the rig is in use.

### The bundle checker says “settings used are unknown”

Keep the recording unchanged. Note the session ID and tell the session
lead. Do not replace the missing settings with today's file. A Phase 3
summary may say “no task params” and the next same-day note “probe unknown”.
Recorded trials and pulse widths are still usable. An older recording marked
“not checked” may predate the settings record (ADR-0288).

### A settings file is broken

The start-up "settings files" list or the red arm line names it. For a file
tracked in git (most of `host/*.json`), see what changed and undo it:

```
cd C:\Users\Celine\Documents\git_repos\os_code_t_maze
git diff host/phase3.json
git checkout -- host/phase3.json
```

Then press **Reload phase3.json** (or restart the rig). Which files are safe to
edit is in [`config-reference.md`](config-reference.md#how-safe-is-an-edit).

### Re-flash or roll back the firmware

Rig GUI and broker closed (**Quit rig**). From the repo root:

```
.\firmware\flash_due.ps1 -Port COM3 -InputFile <saved .bin>
```

- Every build is kept under `firmware\builds\<date>_<commit>\` with a README
  holding its re-flash command. The trusted rollback is the `8e7651b` build in
  `_dev_scratch\firmware_builds\rollback_8e7651b_proto11\build\`, with a copy on
  `Z:\Ravi\code_backup_temp`.
- After any flash, run a short session with animal `000` before a real rat.
- **If the Due is back on `8e7651b`:** that firmware garbles serial lines once
  its clock passes 2 h 46 min. Press **Free Roam** before each rat (it restarts
  the Due's clock) until the current firmware is flashed again.

### Roll back the rig code after a gate

A *gate* is the planned moment new code reaches this checkout; each one leaves a
tag named `pre-gate-<n>` (`pre-gate-1a` exists, Gate 1b will create
`pre-gate-1b`). To go back, with the rig closed:

```
cd C:\Users\Celine\Documents\git_repos\os_code_t_maze
git status
git switch --detach pre-gate-1b
```

- `git status` must be clean first. If it isn't, ask the code owner before
  continuing.
- This runs the older code without deleting anything. To return to the current
  code: `git switch restructure-tmaze`.
- Run a short `000` session before a real rat.
- While rolled back:
  - **Don't run Fit pending sessions or `sync_fit` on sessions recorded after
    the gate.** The older `sync_fit` rewrites the session file and drops the
    newer session labels (mode, group, test).
  - **After rolling back to `pre-gate-1a`, don't save the Roster.** That code
    deletes roster fields it doesn't know (cohort, active).
  - Run **Generate files** once; the session list is rebuilt in the older
    format.
- Firmware does not need re-flashing for a code rollback.

## Bench and test sessions

For a flash check, a demo or hardware testing, tick the yellow **Bench / Test
Run** switch on the Session panel (Storage row) before **Start**, and use animal
id **`000`**. A yellow banner shows while it is ticked. The run is saved to
`<recordings folder>\bench_tests\` and is left out of the session list, the
integrity check, the water total, `sync_fit --all`, DLC and the training log. No
weight is asked. See ADR-0254.

- The switch is off each time Experiment Control opens, and can't be changed
  while a session records. It stays on after **Stop**: untick it before the
  next real rat.
- If the Animal ID is a real rat, Start asks first: **No** if this is the rat's
  real session (untick the switch), **Yes** only for a bench run. The question
  needs the roster (`animals.json`): on a PC that can't read it there is no
  question, so check the switch yourself.
- Don't move bench runs into `phase3_recordings`.

**Gate dry runs** test the real save path, so they run with the switch **off**
and animal `000` (the status line reminds you). Afterwards, add the session id
to the `ignore` list in `host/session_ignore.json` and commit it in the code
repo:

```json
{"schema_version": 1, "ignore": ["000_20261205_143607", "..."]}
```

Ignored sessions stay on disk but are left out of the session list, the
integrity check, `sync_fit --all`, DLC and the training log.

## Where Cohort 2 recordings go

Two settings, one for where the rig *writes* and one for where the Records
Manager *looks*:

1. **Where the rig writes:** Experiment Control, Session panel, **Storage...**,
   **Browse...** to the new cohort folder, for example
   `Z:\Ravi\<your cohort folder>`. Sessions go to
   `<that folder>\phase3_recordings`. This is saved in `host/rig_prefs.json` on
   this PC only.
2. **Where the Records Manager looks:** Records Manager, **Browse...** next to
   **Recordings:** (leave it following the rig's folder), and **Archives...** to
   keep `Z:\Ravi\phase3_recordings` listed as the read-only Cohort 1 archive.
   This is saved in `host/recordings_roots.json`; commit that file in the code
   repo.
3. Derived data (DeepLabCut output) goes to the folder in
   `host/derivatives_root.json` (`Z:\Ravi\derivatives` today). Change it by
   editing that file and committing it.

## Rig notes

- **Rig note...** (Session panel): anything about the rig rather than one rat,
  such as a hardware change, the room, bedding, noise, a procedure change, or a
  bug to fix. Leave **Rats** blank for all rats. It is saved to the records
  repo's rig log, and if a session is running its notes get a marker too.
- **Rig log** tab (Records Manager): review, edit and resolve those notes. Mark
  a bug **resolved** when it is fixed. **Commit records** includes the rig log.
- A note about one rat in one session goes in **Notes...** instead.
- Details: [ADR-0235](decisions/0235-rig-wide-notes-log.md).
