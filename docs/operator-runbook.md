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
are selectable in dev, not approved for live training. For daily sessions
use the procedure verified for the running release. If missing or inconsistent,
check with the session lead; do not substitute this dev guide. For dev checks use only the
isolated dev launcher with the live GUI closed, an empty maze and ID `000`.
When piloting, use the session notes to record actual chocolate sprinkles,
which return arms were blocked, and when that changed. The procedure
describes the intended setup; it cannot detect what was done.

If a shared save reports that inputs changed, note your unsaved edits,
reload and reapply only the changes you still want. Save checks again
after you confirm. If experimental
preparation reports a muted cue, check the selected tone or AM noise in
cue calibration and verify the sound on the empty rig before use.

## Before you start

**Dev:** the standard cued reward is 70 µL of 10% sucrose at center
(365 ms with the supplied calibration). Check the physical setup before
Start. The [preparation checks](config-reference.md#experimental-preparation-in-dev-wp-dc04)
can compare your declarations, not inspect a reservoir. **Start session**
is the only way to activate a task in dev. There is no Arm step
([ADR-0299](decisions/0299-start-only-activation.md)).

- The rig PC is on, the Due is plugged in, and the camera is powered.
- No rat is on the maze until the checklist says so.
- **Roster or reward-calibration changes come before the rat, not during.** Don't
  save Animal roster changes in the Records Manager, and don't run `reward_calibrate`,
  while a rat is on the maze. Both tasks recheck the preview at Start. If an
  input has changed, check the revised plan before pressing Start again.
- Never use the legacy `maze_gui` window to give water during a session: the
  session does not count that water.

## Daily checklist

### 1. Start the rig

1. On the approved GUI release, open **T-maze**. Select the animal owner's
   [experimenter profile](#experimenter-profiles), check the recording folder
   and tracking request, then choose **Experiment Control** or **Open both**.
   **Camera** is the default here. Choose **Classic** for the familiar layout.
   The chooser starts no rig programs until you request them.
   Without a shortcut, open
   an **Anaconda Prompt**, then:
   ```
   conda activate drieu_t_maze
   cd C:\Users\Celine\Documents\git_repos\os_code_t_maze\host
   start_rig.bat --profile <owner initials> --layout camera
   ```
   (`start_rig.bat --profile GY COM5` if the Due is on another port; COM3 is
   the Due's Programming port.)
2. Three windows open: **Rig Broker**, **Lick Tuner** and **T-Maze Experiment
   Control**. Experiment Control's title ends with your experimenter profile
   (or "No profile"); check it matches the animal's owner. If you requested
   both, verify Records Manager opened with the same profile too. If only
   one opened, check the other launcher's error before retrying that app.
   - "Experiment Control - broker not reachable": the broker did not start.
     Close everything and run `start_rig.bat` again.
   - "Experiment Control - settings files": a settings file could not be read.
     Each line says what the rig does instead. Fix the file (see "A settings
     file is broken" below) and restart, or carry on only if the fallback is
     acceptable for today.

### 2. Tracking (Setup tab -> Tracking)

1. **Load model...** for the rat model if it isn't loaded. Loading puts back
   the tracking settings the model was saved with, and some of them clear
   the background, so load before grabbing. If you change a setting and want
   to keep it, **Save model...** again: it stores the settings as they are
   now. A message lists any outline setting (such as the threshold) that now
   differs from when the rat was registered; if tracking gets worse,
   register the rat again. A model you register and never save is not
   copied into the session folder.
2. Empty maze: tick **Enable tracking**, then **Grab background** above the
   camera (and **Save background...** if the maze or lighting changed). The
   status says `Capture requested` until a frame arrives, then `Background
   captured HH:MM:SS`. If it goes back to `Background: none` (for example
   after loading a model), grab again. A capture is not a check: the mask
   now shows beside the camera. With the maze empty it should be almost all
   black. Bright patches where nothing moved are often disinfectant still
   drying: point at a patch to mark the same spot on the camera picture,
   wait for the floor to dry and press **Recapture background**. The
   background lasts until Experiment Control closes, so reuse it for the
   next rat unless the maze, the lighting or the camera changed; it is never
   reloaded from a previous day
   ([ADR-0334](decisions/0334-background-check-beside-the-camera.md)).
3. Optional: **Track head (DLC-Live)** and **Use head for task (CoM fallback)**.
   Set **Use head for task** before Start: it is locked until the session
   stops, even while video is off (ADR-0321).
4. Leave the camera's **Load .pfs...** alone. It is locked while recording, and
   the rig works with its built-in camera settings.

### 3. Firmware mode (Rig view)

1. Check the **Training mode** bar for `Mode: Free Roam`. If needed, click
   **Free Roam** and confirm, then wait for the board to report it. In the
   [Camera layout](#camera-layout-optional), Task shows the same report and
   switch. **Restart Free Roam…** resets the board clock; it is not a required
   second switch (see the special case for rollback firmware below).
2. Optional checks with no rat: fire a valve in **Solenoid test**, play a cue in
   **Audio cue test** (click its header to open it). On a short screen the tool
   column under the maze picture (camera layout: **Rig diagnostics**) scrolls
   with its scrollbar. The mouse wheel
   does not scroll it, so scrolling the column can't change the pulse width.
3. **Flush the line** (rat out of the maze): to prime, load 10% sucrose;
   to clean, load 70% ethanol. Then open **Setup → Valves & cues** and
   press **Flush line (center R2)**, once per activation (default 5000 ms,
   at most 5000 ms; this width is separate from Solenoid test's). The
   status must name **R21** (center R2, the task valve; ADR-0339). Stop if
   it names another valve. `commanded` is not delivered: check actual flow
   on the intended line. The
   button is locked from Start to Stop, Pause and an incomplete Stop
   included, and flushes are not recorded anywhere. Rig view's reward and
   lick totals count from Start to Stop only, so a flush is not added to
   them ([ADR-0336](decisions/0336-classic-totals-start-to-stop.md)). The
   same subtab has
   the speaker test and a link to the full Solenoid and audio cue tests on
   Rig view ([ADR-0333](decisions/0333-setup-line-flush.md)).
4. **Start count** / **Reset count** in the live behavior panel under the
   camera (camera layout: **Behavior detail**) run that panel's own counter
   only. They do not start a session;
   use **Start session**.

### 4. Task setup (Task tab)

In the [Camera layout](#camera-layout-optional), the selectors are under
**Prepare a session**. **Choose a procedure…** means nothing is selected.
Read **This session** and **Before Start**. **Declare liquids…** is the
**Liquids...** button below. **Settings & sources…** opens the detailed
comparison, editors and diagnostics. **Back to session** returns to the
overview. **Open Rig view** only changes tabs; it does not start a session.

1. **Animal ID:** open the list to read the owner's active animals from
   the saved roster. Choose the animal explicitly; `000` is for tests only.
   If a new animal is missing, check its saved owner and active status in
   **Animal roster**, then reopen the list. Without a profile, type the ID
   (an alias such as "Rat 600" is accepted). Check the displayed ID even
   if the board filled it in. An empty field blocks Start, including Free
   recording. After entering the ID, choose the procedure again.
   **Liquids...** beside it opens the 3 × 3 grid of ports (left, right,
   center) by valves R1 to R3. Set each cell to the liquid you loaded, or
   leave it empty, then **Save** (kept on this PC). The task always rewards
   from R2. Each cell shows whether that valve has a measured curve. The
   grid is locked from Start to Stop, and a change before Start redraws
   the preview.
2. **Procedure:** choose this session's procedure from the one list
   ([ADR-0332](decisions/0332-fresh-procedure-choice.md)). Nothing is
   chosen when the window opens, after a change of Animal ID or after Stop,
   even for the same rat again, and **Start session** stays greyed until you
   choose. The Task tab does not show the rat's assignment on the Roster
   tab: work from your own plan. Choosing something else does not change the
   roster.
   - **Shaping: ...**: Habituation, Guided, Independent or a legacy phase.
   - **Cued: Standard (phase3.json)** or **Cued: ...** a named cued procedure:
     the cued left/right task.
   - **Free recording**: the rat on the maze with no task. The bundle includes
     serial activity and settings; video is optional. Neither task is enabled.
     **Elapsed** in the Camera Rig and Metrics headers is time since session
     Start, not video length or a training limit. It freezes at Stop.
     Only manual reward presses contribute to water (see step 6).
     Start needs `Mode: Free Roam`;
     the stage is `Free`; the summary lists the hand-given water and the
     notes only (ADR-0284). Nothing else to set on the Task tab: go to the
     Session panel.

   Choosing a different kind of procedure clears the old draft and checks
   for pending cue silence. If **Controller switch stopped** appears, the
   new procedure was not chosen. After Stop or a new Animal ID with a cue
   still to silence, nothing is chosen but the old procedure's panel stays
   in view.
   Keep the rat off the maze, confirm silence, then use **Quit rig** and
   relaunch (step 9). Do not start another recording in that window.
3. **Phase 3 Cued (dev, [ADR-0294](decisions/0294-prepared-cued-session.md)):**
   after entering the Animal ID, choose **Cued: Standard (phase3.json)** or
   a named cued procedure in **Procedure** (step 2); **Procedure and
   preview** shows it. Changing or clearing **Animal ID** clears the
   choice, the dummy side and session edits. So do Stop, and removing an
   alias from the roster or moving it to a different animal while it is selected.
   - Check the **Task reward** line under the Animal ID against the actual
     liquid in that valve; click **Liquids...** to declare it
     ([ADR-0306](decisions/0306-declare-the-liquid-in-each-reward-valve.md)).
     Compare **Usual** with **This session**:
     sound pair, HIGH/FAST side, reward volume and calculated valve time,
     top-ups, trial and minute limits, probe window and drawn threshold.
     For Cohort 2 check **2 Hz slow / 32 Hz fast** for `pilot_auditory_am`
     or **4 / 8 kHz** for `pilot_auditory_tones`. The AM rates match
     Cohort 1, so check the procedure key as well as the sound.
     For tones, HIGH must exceed LOW both in the requested pitches and in
     the calibrated commands. If refused, check both pairs before Start.
     Only dummy `000` lets you explicitly pick left or right. For a real
     animal with a missing or wrong side, correct the Roster, not the preview.
   - For one run, **Edit this session** unlocks the controls on the tab.
     Change reward in µL, not milliseconds. For example, under **Settings
     and sources**, shorten the limit from 60 to 45 minutes, then untick
     **Probe this session** on **Procedure and preview** (Camera: **Back to
     session**, then the checkbox under the procedure). The mapping and
     daily target stay put. Select an edited row and click **Undo selected**
     to revert it, or **Reset session edits** to revert all. Changing the
     animal, controller or procedure discards edits even if you switch back.
   - **Probe this session** is a shortcut before Start; no need to unlock
     the other controls. In Camera it appears only with a prepared session.
     **Enabled, but no windows configured** means the switch is on but
     there is no scheduled threshold. Check the plan before proceeding.
     If preparation fails, fix the warning first. During a shared edit,
     **Probe in shared procedure** is in the editor and changes the shared
     draft only. Use **Reload** to discard that draft. Unticked means no probe.
     In the auditory pilots
     the drawn trial is the earliest possible trigger: the first eligible
     correct choice at or after it goes unrewarded, then the next ten
     trials do too at the supplied settings. The session may end sooner.
     The Rig view's **Disable probes** button is available only during
     recording, when the change can be saved as a session note.
   - Check the Rig view trial ribbon and scroll **Planned trials** in Task
     before Start. Classic Task also has a ribbon. They show the same
     initial order. **Provisional** means
     probes or corrections can change later trials. Refreshing or editing
     the reward keeps the seed; **New** deliberately redraws it.
   - For a lasting change, open **Settings and sources → Edit shared
     procedure**. This starts with the base or named preset on disk, not
     the animal's settings or today's edits.
     **Save shared** asks you to confirm the differences and lists
     affected roster assignments. A base change can affect everyone.
     **Reload** cancels the shared edit. If only some animals need a lasting
     difference, [create and assign a separate variant](config-reference.md#five-pilot-procedures-dev-preparation-only).
   - Resolve any warning and check **This session**. Start fixes the seed,
     settings, sound calibration and reward duration. Stop before changing
     them. Phase 3 can record while the task waits for Free Roam, tracking
     or a valid zone map. `gated:` names the missing condition. **If Free
     Roam is missing during recording, keep the rat off the maze and Stop.**
     The mode controls are locked until Stop. Select Free Roam, wait for
     `Mode: Free Roam`, review the new preview and Start a new session.
     `waiting for tracking frame`
     means the checks passed but the task has not seen a new frame yet.
     After Start or a gate reopening, the tracker must see the rat at
     the hub before a departure up the stem can start a trial.
4. **Rules Shaping (dev, [ADR-0293](decisions/0293-shaping-preview.md)):**
   enter the Animal ID and choose its **Shaping: ...** phase in **Procedure**
   (step 2). In **Liquids...** declare
   the exact liquid in R2 of every port the phase rewards (normally
   `10% sucrose` at center); the **Task reward** line names the valve.
   Verify the physical setup; the software cannot inspect it.
   - Compare **Usual** with **This session**. Check the volume, port and
     calculated duration, e.g. 70 µL = 365 ms on today's center curve.
     A conflicting roster volume, missing measurement or different liquid
     blocks preparation. Resolve the discrepancy before Start.
   - For a temporary change choose **Edit this session**. Select a changed
     setting and click **Undo selected**, or **Reset session edits** for all.
     Changing animal, controller or procedure, Reload and Stop discard edits.
   - For a lasting change, **Edit shared procedure** starts from the file,
     discarding temporary edits. **Save shared changes** lists the differences
     and potential users. Cancel unless this is intended for everyone who
     selects the procedure. Tell the developer about the tracked change.
   - Check the preview and confirm Free Roam. Start fixes the rules and
     reward settings for this recording. Stop before changing them.
   - For Cohort 2 choose **Habituation** (`pilot_habituation`), not legacy
     **Phase 1**. Both offer one free reward on the first eligible well
     arrival before an earned reward. A rat already at the well must leave
     the hub and come back first.
   - In **Habituation**, check both lick top-up limits are **1**. An eligible
     lick can add one 70 µL delivery after the free reward and one after
     each earned reward, never a second in the same visit. The Stop summary
     includes any free-reward top-up in its first-reward pulse count.
     **Guided** and **Independent** have both top-ups off by default
     ([ADR-0326](decisions/0326-cohort-2-pilot-defaults.md)).
   - **Habituation** starts with a 20-minute limit only. Other shipped
     shaping phases start with **150 rewards or 45 minutes** from **Start
     session**, whichever comes first. The Rules status line counts down
     (`cap: 87/150 · 22:10/45:00`). A sent free reward counts toward the
     cap, but not the earned benchmark. Lick top-ups and **Solenoid test**
     presses count toward neither. The Guided and
     Independent benchmark (105 earned in 45 training minutes) is separate
     from both limits. It never moves the animal on automatically. At Stop
     the session summary shows `Earned in window: 98 in 45:00 observed
     (saved benchmark: ≥105 in 45 min)`; compare the two yourself. "of the
     45:00 window" means the session stopped earlier, "at least" means some
     records could not be read, and "not sent" counts earned rewards whose
     command failed or may not have gone out (left out of the count).
   - **Pause / Resume** (the rig control bar's Pause button, which controls the Rules tab while it is recording) stops
     rewards at once; unsent rewards and top-ups are dropped, not replayed.
     Recording and tracking go on. Paused time does not count toward the
     time limit; the countdown shows `· paused m:ss`. Resume never reopens a
     limit that has already ended training (ADR-0301).
   - **Pause in Phase 3 (T-maze task):** if the rat has not yet made its choice,
     the trial is run again as a new attempt after its next fresh departure from
     the hub (the paused attempt stays in the file, labelled). If it had already
     chosen, the choice keeps its score and the task moves on to the next trial;
     a reward already earned is still counted. Neither is retried once the time
     limit has passed (ADR-0303).
   - **Automatic pause when the rig fails** (ADR-0318). The session pauses by
     itself, shows why in the status line and adds a session note, when the camera
     stops, the tracker gives no answer for 2 s, requested video stops saving,
     tracking is switched off, or the recordings drive is nearly full (between trials
     when critical, at once when urgent; the video is closed). A rat the tracker
     cannot see does not pause. It never resumes by itself: Resume is refused,
     with the reason, until the fault is gone; after lost video, tick **Record
     video** to start a new segment first. To go on without video instead,
     leave **Record video** off (it unticks itself after a loss) and press
     Resume: once nothing else is wrong it asks "Resume without video?" (No
     keeps it paused); Yes resumes and saves your choice as a session note
     (ADR-0321). If a behavioural file stops saving, the
     session halts: manual reward presses are refused too. Press Stop, check
     that closing succeeded and resolve the fault before a new session.
     Follow step 7 for **Stop incomplete**. A failed video start leaves its
     files as `*.partialN` in `video/`; keep them.
   - **No Back or Repeat button in Phase 3** (ADR-0304, ADR-0305): to run an
     unchosen trial again use Pause and Resume; a trial the rat already
     started still finishes after the time limit, even if it went back to the
     hub first.

### 5. Session panel (Rig view, bottom right)

1. **Trainer:** your initials. The reward liquid is no longer set here: it
   is declared per valve on the Task tab (**Liquids...**, step 4).
2. Check the bold **Mode:** readout matches what you picked on the Task tab.
3. Check **Disk: ... GB free** is not red.

### 6. Run the session

1. Press **Start session** with the rat **off the maze**.
2. If no weight was entered today, a **Pre-session weight** box asks for it.
   Type the weight. Cancel asks "Start the session without a weight?". The
   session clock starts only after this box closes.
   Start checks the preview again after each question, including the Bench
   confirmation. If it changed, keep the rat off the maze. Check the revised
   procedure, side, reward, limits and planned trials before pressing Start again.
   An invalid animal ID clears session edits, even an unfinished number.
   Check the ID and re-enter only the changes you still intend.
3. Start checks the required files. With **Record video** on, it also waits
   for the video writer and frame log, including in Bench and Free.
   Do not start a separate camera recording.
   Wait for `ACTIVE <session id>`, check the ID and resolve any warnings in
   `[...]` before placing the rat on the maze. If Start is refused, keep the
   rat off the maze. Neither host task runs during preparation or after a
   failed Start. Check **Free Roam** and task readiness before training:
   the board can run its own task in other modes. If any activity was
   possible, remove the rat, note possible trials and rewards in the rig log
   and review them with the session lead before retrying. Do not assume zero
   water. Keep any partial folder (see warnings below).
   For both tasks, the body tracker starts a fresh position estimate when
   the task opens or reopens. It may briefly show `ACQUIRING`. Check that
   tracking has locked onto this rat before expecting a choice to count.
4. **Notes...** for anything about this rat and session. **Rig note...** for
   things about the rig itself (see "Rig notes" below). To mark a moment
   without stopping to type, click **Mark moment** (same as Ctrl+Shift+N): it
   saves an empty note with the time, shows `Marked HH:MM:SS · trial N` (the
   trial number as on the ribbon and in the trial CSV; no trial outside a
   cued session) beside the
   buttons, and you add the text later in **Notes...**. A mark made between
   sessions goes into the next session's notes; delete it there if unwanted.
5. Give hand rewards from **Solenoid test** only after Start. From then until
   Stop, every press (any valve) is listed in the session's
   `task/manual_pulses_<id>.csv`, and reward-spout presses count as water.
   Presses before Start are in neither. Presses still work while paused.
   A reward valve (R1–R3) with no declared liquid or no measured calibration
   is greyed out during a rat recording (not in a Bench / Test Run, where
   every valve stays usable). Tick **Allow uncalibrated reward valves**
   under the buttons to use it; the summary then lists the press as unknown
   volume. R1 and R3 (buttons `R<port>0` and `R<port>2`) are never
   calibrated; the summary lists their presses apart, as "on R1/R3". The
   box clears itself at every Start and Stop. Drain and rinse are never
   blocked and never count as water (ADR-0307).
   **Pulse (ms)** goes back to 365 ms (the standard 70 µL of sucrose) at
   every Start, so a width typed between sessions is never the first hand
   reward. A width you type after Start stays until the next Start. The
   line under the box shows the estimated µL per click. Prime and clean the
   line from **Setup → Valves & cues** between sessions, not here (step
   3.3); that button is locked from Start to Stop, Pause included
   ([ADR-0333](decisions/0333-setup-line-flush.md)).
   Keep **Audio cue test** for the empty maze too: during a session it
   plays to the rat, and its **Stop** can cut off a task cue.
6. The first enabled limit ends training, not recording. Placement and
   idle time count from Start; paused time does not. Only the current trial
   or reward visit can finish, including eligible top-ups, unless interrupted.
   Never extend a session to finish a probe block. At `CAP REACHED` use
   **STOP SESSION - cap reached** as below. **Solenoid test** still works.
7. To follow the session's measures, open the **Metrics** tab. Its top line
   shows the same session state as the Rig view (red for a fault or the
   limit, amber when paused), the clock and video, with **Mark moment**,
   **Pause/Resume**, **Stop session** and **Back to Rig view**. The line
   under it repeats the Session panel's status, including why a Resume was
   refused. Stop here is the Session panel's Stop; start sessions only from
   the Rig view. Click any plot to inspect one trial in every plot; the line
   under the traces lists what was recorded at it and **Clear** removes it.
   **Hide plot options** gives the plots more height without changing them.
   The plots keep their zoom and inspected trial while you are on the Rig
   view ([ADR-0338](decisions/0338-metrics-shared-trial-axis-and-session-strip.md)).

### 7. Stop

1. Take the rat out, then press **Stop session** (or **STOP SESSION - cap
   reached**). Stop blocks automatic cues and rewards, finishes saving events
   already received and waits for video to finish. The Phase 3
   results stay visible, read-only. Wait for **session ended**. If you see
   **Stop incomplete**, keep the rat off the maze and press Stop again.
   Start and **Solenoid test** are blocked until Stop finishes.
   If the warning persists, leave the window open and contact the session lead.
   If **CUE_OFF not sent** appears, keep the rat off the maze and check the
   broker connection. The rig retries even without tracking. **Start session**
   is refused while the command still cannot be sent. Confirm the tone has
   actually stopped before preparing another session or quitting.
2. There is no summary pop-up. The water earned in **this session only**, and
   its shortfall against the daily target, are written to
   `summary/session_summary_<id>.txt` in the session folder and the
   cap-reached note (for Rules Shaping, the water earned only). That
   shortfall ignores the rat's other sessions, bottle water and supplements,
   so do not set the supplement from it.
   Check the status line after **session ended**:
   today's water for this rat, counting every session of the day once, bottle
   water and supplements already entered, and the estimated supplement still
   to give. If it says the supplement is **not shown**, something is missing
   (a root that could not be read, a session folder of that day that could
   not be opened or has no manifest, a delivery file that was not saved or may
   be missing deliveries, a delivery with no volume estimate, timed access or
   water on/off times with no volume, a value that is not a number, no
   target); the known amount is still shown. Clock times and minutes are
   never turned into millilitres. A session's detail on the **Sessions** tab says
   "delivery record: INCOMPLETE (...)" when its delivery file may be missing
   deliveries.
3. **Before relying on an estimate**, check the rat and sessions against
   today's log. After a copy, restore or folder change, compare duplicate
   session IDs across the recording and archive folders. Only the first
   copy is used, even if damaged. A summary naming a different rat can
   still contribute numbers without a warning ([FW-0116](future-work.md#fw-0116-flag-differing-copies-of-a-session-and-a-disputed-animal)).
   If copies or IDs disagree, or the estimate is unavailable, do not use
   the displayed amount to decide the supplement. Keep both originals,
   check the manifest, animal state, summary and deliveries with the session
   lead, and reconcile the whole day by hand. Record any identity dispute
   below. After resolving it, regenerate and check the totals again.
4. Enter the home-cage supplement given in the Records Manager (step 9).
   The **Saved water** panel beside the Daily entry form and the **Weight &
   water** tab show the same estimate per rat, read from the recordings at the
   time shown (**Re-read recordings** after a later session). A **?** in the
   Daily history's water cells, or "Water not shown" on the chart, means the
   identity corrections file cannot be read; report it. **list behind** means
   that day has recordings missing from the session list or indexed from a
   different copy. Check the folders and run **Update session list & reports**
   (Data management) before using that day's total. The list and Stop use
   the first copy with a readable session manifest, not necessarily the
   most complete recording. If copies disagree, reconcile them manually.
   **folders offline** means no recording folder could be listed. A new
   readable empty folder is normal. **Recording scan incomplete** means a
   folder or session could not be read (including a damaged or inaccessible
   session manifest), or the folders are empty despite
   an existing session list. Check the profile, drives and recording
   folders, then **Re-read recordings**. Do not assume missing water is zero.
   **Sessions** reads **Daily supplement** from the saved daily record for
   the displayed animal and date. Saving or re-reading updates it without
   rebuilding reports. Count it once for the day, not once per session.
   If unavailable, check the daily rows and animal ID decisions. For disputed
   or reassigned sessions use **Daily entry** to review the affected days.
   **not re-read** means the recordings have not been read since that day
   ended; the window re-reads them shortly after midnight, or press
   **Re-read recordings**. If a
   session was recorded under the wrong rat, select it on the **Sessions** tab,
   check **Editing as** shows your initials and use **Review animal ID...**:
   *disputed* counts it for neither rat until resolved, *confirmed* counts it
   once for the other rat, *cleared* undoes the decision. The recording is
   never edited. Use **Review & commit records...** afterwards. The Sessions
   tab also lists each session's earned count in its benchmark window; the rig
   does not count training days or say when to advance a rat.

### 8. Next rat

- Change **Animal ID** and choose the procedure again (step 4.2): Stop and
  a new Animal ID both clear it.
- **Phase 3 Cued:** Stop clears session edits.
  Check the procedure, cue side, reward, limits, probe and new schedule as
  in step 4. A pinned seed can repeat the order; **New** draws a fresh one.
- Changing Animal ID clears the draft. Check the new preview.
- Recording the *same* rat again (for example after a camera problem) also
  gets a new trial order and session limit. **Probe this session** goes
  back to the rat's default.
  To shorten only this run, click **Edit this session**, change the
  limit and check the preview. At Start a
  note on the timeline names the rat's earlier Phase 3 sessions today (since
  Experiment Control was opened), with their trials, task water and probe.
  Each session's summary counts only its own water; set the supplement from
  the status line after **session ended** or the Records Manager's Saved water
  panel (Daily entry) or **Weight & water** tab, which add up the
  whole day (step 7).
- There is no **Restart** button (ADR-0298). To begin again, even for the same
  rat, click **Stop**, choose the procedure, review the preview and click **Start**: the new recording gets its
  own folder, a fresh trial order and a fresh session limit, so a rat can never
  earn a second cap's worth of water inside one recording. Old recordings that
  used Restart (files ending `_r1`) still open and report their earlier runs'
  water as before.
- **Rules Shaping:** check the animal, phase, liquid and reward line.
  A new recording starts with fresh rule history and its own limit.
- Repeat from step 5.

### 9. End of day

To clean the line, take the last rat out, load 70% ethanol and use **Flush
line (center R2)** (step 3.3). Then, in Experiment Control, click
**Quit rig (close all windows)** and confirm. This
stops any session, requests cue silence, and closes the broker and Lick Tuner.
The window's X also stops the session, but leaves the other two windows open.
If either shows **Stop incomplete**, the windows stay open. Keep the rat off
the maze and press **Stop** again. Wait for **session ended** before quitting
again. If Stop still fails, leave the windows open and contact the session lead.
If you see **Quit paused**, a cue may still be sounding, even before Start.
Keep the rat off the maze and leave the windows open for the automatic silence
retry. Changing controllers, starting another recording are blocked.
Check the broker connection, confirm silence and try quitting again. If it
persists, contact the session lead. Relaunch before training.

Then open **Records Manager** in **T-maze** under the same owner's profile
(`start_records.bat --profile <owner initials>` in `host\`; see
[Experimenter profiles](#experimenter-profiles)):

1. **Editing as:** verify your initials (the list is `host/operators.json`).
   This names who made each change; the header also shows the profile, which
   decides whose rats are listed.
2. **Daily entry** tab, for each rat: choose the **Animal ID** (or click it
   in the **Today** row). The heading under it names the open record, animal
   and date, and says whether it is saved. Enter **Weight (g)**, **Task
   supplement (mL)** (measured water given in addition to task rewards),
   **Main supply (mL)** (measured home-cage water on a day without training),
   the water schedule and method, and **Daily notes**; timed access and ad-lib
   times are under **Timed supplement & ad-lib periods**. Then **Save daily
   record**. Rig task and manual rewards come from the sessions; don't type
   them. Choosing another animal or date with unsaved changes asks first.
   Saving only changes the fields you edited. If you change or clear a value
   that was already saved, the window shows old and new and asks first. If
   another editor saved a different value in the same field, nothing is
   written and both values are shown: note yours, **Discard changes**, and
   re-enter what is still needed. **Set schedule or method for a date
   range...** (under the timed-supplement section) applies one schedule or
   method to several days; it also lists any saved values it would replace
   and asks first. If a save is busy or the animal's owner, ID or aliases
   changed, preserve your draft, check the current roster and reload before
   reapplying. Don't change ownership to bypass a refusal. If the day changes
   with a draft open, the date stays fixed; check it before saving and use
   **Back to today** to start today's entry. Use `YYYY-MM-DD` for dates.
   After a rename, use the current ID; the old ID stays on the original row.
   If two rows match the same rat and day, stop and ask the records lead
   to reconcile them before training. A weight without a baseline is still
   a weighing, but the percentage cannot be checked.
3. **Data management** tab, **Align video and rig clocks...** lines up video
   and Arduino clocks for eligible recordings. No video means no video fit.
   Tools expecting one video, including `sync_fit` and offline DLC, refuse
   multiple segments. Keep every segment and report the gap; do not
   substitute the first clip.
4. **Update session list & reports** (rebuilds the session list and the
   Excel workbooks). Close Excel before updating or importing and leave it
   closed until the job ends. A warning lists changed or unverified workbooks,
   including on first use. Choose **No** unless you intend to replace those
   edits. Save copies and compare **Entry** and **Annotations** with the
   current records before choosing **Import workbook edits**: it reads both
   workbooks and can restore old values. Opening a tab never runs anything; progress and failures
   stay in the header while you use other tabs. If you edit during a job,
   its result keeps your draft even on failure. Finish the edit and choose
   **Reload saved records** to see the updated files.
5. **Check for record inconsistencies**: read anything new.
6. **Review & commit records...** makes a local commit of the saved shared
   records files, including other editors' saved changes. It does not push and
   does not include recordings. Push the same day, from an Anaconda Prompt:
   ```
   git -C C:\Users\Celine\Documents\git_repos\os_code_t_maze_resources push
   ```
7. Optional, overnight: **Run offline tracking...** (DeepLabCut). It refuses
   to run while the rig GUI is open.

If a red line in the header says another window changed a records file, the
window is still showing the values it loaded: press **Reload saved records**
(Data management) when you have no unsaved changes.

## Camera layout (optional)

`start_rig.bat --profile <initials> --layout camera` opens the same Experiment
Control with a camera-led Rig view ([ADR-0330](decisions/0330-camera-led-rig-view.md)).
The tasks, sessions, records and Quit rig are the same as the usual layout; only
where things sit differs. The layout is fixed until the window closes.

- **Task** ([ADR-0349](decisions/0349-camera-task-overview.md)): use the
  [Task setup steps](#4-task-setup-task-tab). **Free recording** is a
  procedure, not a board mode. **Switch to Free Roam…** and **Restart Free
  Roam…** use the same confirmation as Rig view and are locked until Stop,
  even on Pause. The last report is not a check of camera or reward delivery.
  On a shorter screen, use the right scrollbar for the overview and the
  list's own scrollbar for planned trials.
- **Top line:** the rat, mode and stage, your profile, trainer and Start time,
  the session state in the middle (red for a fault or a reached limit),
  behavior and video saving, and training time against the limit.
- **Camera:** the whole field. **Center licks** and **Valve pulses** in its
  bottom corners count licks on the center port and center valve pulses from
  Start to Stop (they keep the last session's numbers until the next Start);
  they are signal checks, not water intake. Untick them under
  **Camera & tracking**. Hand rewards or valve tests between sessions are not
  counted.
- **Session limit:** the red "Limit reached" in the top line replaces the
  blinking banner of the usual layout's maze schematic.
- **Side buttons:** **Readouts** (the figures), **Camera & tracking** (camera
  status, recording format, zones, calibration), **Rig diagnostics** (the maze
  schematic, **Solenoid test**, reward and lick counts, **Training mode**,
  audio cue test) and **Behavior detail** (the full behavior panel). The
  checklist steps that say "Rig view" for these tools are under
  **Rig diagnostics**. **Manual reward** in the bottom bar opens it; it sends
  nothing by itself.
- **Trial ribbon** (cued sessions): one column per trial, numbered as in the
  trial CSV. Right is the upper row, left the lower; the ring is the cued side,
  the dot the rat's choice. Dashed or "?" marks are not final yet. Click a
  trial for its details. **Current** returns to the running trial;
  **Compact** moves the ribbon into the side column for a larger camera;
  **Wide** moves it back. Both show the plan's cue mapping (pure tone
  frequencies or AM noise rates and sides), even with upcoming trials
  hidden. This key does not confirm playback. **Draw** marks the planned
  probe start, **Start** the trigger, and **P1**, **P2**, etc. the
  follow-ups. A **?** still means provisional.
- **Bottom bar:** Mark moment, Notes, Rig note, the status line, Manual
  reward, the trial controls with **Pause** last, and **Start session** /
  **Stop session** at the right.

The task/manual water split in both layouts uses recorded commands and
calibration, not the firmware's "manual" echo. Unknown or uncertain amounts
are not zero. Check the Stop report and all recording folders before relying
on a total. **Reset pulses** clears a diagnostic count, never session water.
In shaping, **Reward events** includes the initial free reward. A fault or
incomplete save takes priority over totals. Rig, Behavior and Metrics show
cued results only for the matching session. The labelled last-session
water estimate stays until the next Start.

Only one Experiment Control can run on a PC, including Remote Desktop. If
the guard cannot establish exclusive control, check all Windows sessions
with the rig lead. Do not bypass the guard.

## Warnings and refusals

| You see | What to do |
|---|---|
| **Session - another experimenter's rat** | Nothing was recorded. Quit the rig and select the animal owner's profile in **T-maze**. If the roster names the wrong experimenter, the owner corrects it first. Never change the experimenter just to get past this. |
| **Session - rat has no experimenter** / **animal not on the roster** | Nothing was recorded. Check the Animal ID. Otherwise ask the rat's owner to set it as **Animal owner** (or add the rat) in the Records Manager's **Animal roster** tab, then press Start again. |
| **Session - no experimenter profile**: "... start here anyway?" | Answer **No** and select the owner's profile, so the session and water land in their records. Answer Yes only if the owner agrees and will add the shared folder to their records. |
| **Session - no procedure chosen** | Start was pressed with nothing in the Task tab's **Procedure** list (it clears after Stop and on a new Animal ID). Nothing was recorded. Choose the procedure, check the preview and press Start again. |
| **Session - rig not in Free Roam** | Rules Shaping or Free Recording refused Start. In Rig view click **Free Roam**, wait for `Mode: Free Roam`, recheck the selection and press Start again. For an **active** Phase 3 recording, Stop first (step 4). |
| **Session - review changes** | Nothing was recorded. Check the ID, mode, Bench choice, physical liquid, calibration and revised preview. Resolve errors and press Start again. |
| **Session - shutdown incomplete** | Keep the rat off the maze, confirm cue silence and retry **Quit rig**. Do not start another session. |
| **Session - check failed** | Check the named task and preview. If the error repeats, stop and report the message. |
| Session summary note: "the ... tab's task data could not be read" | Report it. Review the delivery log, manual presses and any failed or uncertain commands with the session lead. Reconcile the day as in step 7; a trial count cannot establish volume. |
| **Task preview**: "no measured curve" | Check the actual port and liquid against the declaration and procedure. If the measurement is missing, stop and ask for calibration. Do not choose a different liquid to get past the warning. |
| **Task reward** line red | The task's valve (R2 of the named port) is empty, holds another liquid than the procedure, or has no measured curve. Fix the declaration in **Liquids...** to match what is physically loaded, or stop and ask for calibration. Do not declare a different liquid to get past it. |
| **Stop the session before changing the liquids** | The grid is locked while recording. Stop first. |
| **Pre-session weight** | Enter today's weight, or confirm starting without one. |
| **Phase 3**: "phase3.json could not be used" | Check `host/phase3.json` for a typo or unknown key. Fix it, press **Reload**, check the preview and press Start again. |
| **Phase 3**: unknown procedure or missing side | Verify **Procedure**, then the Roster's **cued preset** key and **cue mapping**. Check the named block in `host/phase3_presets.json`. Do not clear an assignment just to bypass a refusal. |
| **Controller** / **Switch training mode**: "Stop the session first." | You tried to change the controller or the firmware mode mid-session. Stop first. |
| **Start failed** | Keep the rat off the maze. Check that the task is inactive and silent. If any activity was possible, follow step 6.3. Preserve the partial folder; never remove `START_FAILED.txt`, even if you see a manifest. Check the named file, storage and Camera. Finish any independent recording separately. Wait for the writer to close. Once resolved, review the preview and edits, then start a new recording. |
| **Start failed: cue may still be sounding / cleanup incomplete** | Keep the rat off the maze. Check sound and the broker connection. Use **Quit rig** and retry Quit after reconnecting. Verify silence. Do not press Start to clear this warning. This also applies after a folder collision. |
| **Session - recording already exists** | Recording did **not** start. Leave the existing folder untouched, even if empty. If the rat was on the maze or activity was possible, follow step 6.3 before retrying. Otherwise keep the rat off the maze, check Animal ID, wait a second, review the preview before Start. If this repeats, check the computer clock. |
| **Session - cannot create recording folders** | Recording did **not** start. Keep the rat off the maze and check for silence. If activity was possible, follow step 6.3. Leave partial folders untouched. Check **Storage...**, drive availability, free space and write access before preparing a new session. |
| **Session - not enough disk space** | Nothing was recorded. The drive cannot hold the session's time limit (90 min when it has none) at the chosen video codec, plus room to close the files. Free space or choose another folder in **Storage...**, then press Start again. Do not shorten the limit just to get past this. |
| **Session - session limit unreadable** | Nothing was recorded. Check the task's settings and preview, then press Start again. If it repeats, stop and report the message. |
| **Storage**: "Can't change the recordings folder while a session is running." | Change it between sessions. |
| **Storage**: folder greyed out, "from experimenter profile ..." | Your folders come from your profile file. Change them there (see [Experimenter profiles](#experimenter-profiles)). |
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
| `tracking_file` | The session's tracking file (every position, with or without video) stopped saving; positions after the error are missing from the bundle. Training halts for the rest of the session and cannot be resumed: press **Stop**, check free disk space and note it with **Rig note...**. If it happens at Start, Start fails like a video that will not open. |
| `tracker`, `task_position`, `vision_actuation`, `track_subscriber`, `fast_view_subscriber` | A software fault. Finish the session, note it with **Rig note...**, and send the console window's `[rig error]` lines to whoever maintains the rig. |

**Clear** in the details window and Session Start both empty the badge, except
for parts that are still broken (DeepLabCut helper stopped, camera not open):
those stay red until they work again. See ADR-0255.

### Camera drops frames

The camera status line shows `src-drop`, `q-drop` and `net:` counts. If they
climb during a session, check the camera's network cable and finish the
session. Note it with **Rig note...**. Never run `dlc_offline` (**Run offline tracking...** in the Records
Manager) while the rig is in use.

### The bundle checker says “settings used are unknown”

Keep the recording unchanged. Note the session ID and tell the session
lead. Do not replace the missing settings with today's file. A Phase 3
summary may say “no task params” and the next same-day note “probe unknown”.
Recorded trials and pulse widths are still usable. An older recording marked
“not checked” may predate the settings record (ADR-0288).

### A settings file is broken

The start-up "settings files" list or the task warning names it. For a file
tracked in git (most of `host/*.json`), see what changed and undo it:

```
cd C:\Users\Celine\Documents\git_repos\os_code_t_maze
git diff host/phase3.json
git checkout -- host/phase3.json
```

Then press **Reload** (or restart the rig). Which files are safe to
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

**GUI release:** Stop and preserve any partial bundle. With the owner's
authorization, close both applications and helpers, check the exact recorded
live-before revision and clean code checkout in a fresh live shell, and use
the **new GUI gate's** verified rollback point. Do not use `pre-gate-4-i`.
Restore the previous shortcuts, not the chooser. The previous release
already supports profiles but has a different procedure-selection workflow.
Verify the profile, Trainer, Editing as, preview, storage and a supervised
`000` run against its own runbook before resuming. Keep all newer records,
recordings and change logs. Classic changes the layout only.

#### Historical Gate 4-I instructions only — not the GUI release

A *gate* is the planned moment new code reaches this checkout. Just before it,
the gate procedure tags the commit the rig was really running as
`pre-gate-<name>` and copies the untracked settings (below) to a dated backup
folder. Gate 4-I's tag is `pre-gate-4-i`; on 2026-12-18 the live code was
`b756fd4`, and the gate rechecks that on the day. (`pre-gate-1a` is the
only older tag; Gate 1b was folded into Gate 4-I, so there is no
`pre-gate-1b`.) See ADR-0325.

To go back, close the rig and Records Manager. In a fresh live shell
without dev overrides, check the tag against the recorded live-before
commit and check for local edits:

```
cd C:\Users\Celine\Documents\git_repos\os_code_t_maze
git status
git rev-list -1 pre-gate-4-i
```

Stop if the checkout is dirty or the commit differs. Otherwise, with
the code owner's approval:

```
git switch --detach pre-gate-4-i
.\host\make_desktop_shortcuts.ps1
```

- This brings back the older code **and** its tracked settings
  (`phase3.json`, `rules.json`, `session_ignore.json` and the rest of the
  committed `host\*.json`). Nothing is deleted: files added by the gate, such
  as `host\experimenter_profiles\`, come back when you return.
- **Records are not rolled back.** Everything saved in
  `os_code_t_maze_resources` and the recordings after the gate stays. The
  older code reads the newer roster without losing fields (experimenter,
  preset, cohort), and the daily log, annotations and rig log have the same
  format in both.
- **Untracked settings stay as they are** (`host\rig_prefs.json`,
  `host\records_manager.json`, `host\machine_local.json`, `host\ratmodels\`,
  `host\head_models\dlc\`, `host\data\`): the older code reads them as they
  are. If one is broken, copy it back from the gate's backup folder.
- **Shortcuts:** the last command recreates the "T-maze Rig" and "T-maze
  Records Manager" pair. Don't use the "(RJ)" / "(GY)" shortcuts while rolled
  back: the older launcher doesn't know profiles. The rig one opens the
  windows but its broker window shows a serial-port error, so nothing reaches
  the rig; the Records Manager one stops with "not found". Close everything
  and use the pair without initials.
- Run a short `000` session before a real rat.
- While rolled back:
  - **Cohort 1 rats only.** The older code has no presets and no pilot
    procedures. A Cohort 2 rat would get Cohort 1's sound (AM 32 / 2 Hz) with
    the probe on, and, if its reward volume is blank, a reward worked out from
    its daily water (about 67 µL for 8 mL) instead of 70 µL. Don't train
    them until the code is back; give their water outside the task and enter
    it in **Daily entry** (Bottle water or Supp. water) as usual.
  - **Don't run Fit pending sessions or `sync_fit` on sessions recorded after
    the gate.** The older `sync_fit` rewrites the session file and drops the
    session labels (mode, group, test, epoch), the ephys block and the list of
    video segments.
  - Identity corrections are ignored: a corrected session counts under the
    ID it was recorded with.
  - Run **Generate files** once; the session list is rebuilt in the older
    format.
- To return: close everything, check `git status` is clean, `git switch
  restructure-tmaze`, rerun
  `.\host\make_desktop_shortcuts.ps1` with and without `-Profile` as at the
  gate, and press **Generate files** in each Records Manager.
- Firmware does not need re-flashing for a code rollback.

## Bench and test sessions

For a flash check, a demo or hardware testing, tick the yellow **Bench / Test
Run** switch on the Session panel (Storage row) before **Start**, and use animal
id **`000`**. A yellow banner shows while it is ticked. The run is saved to
`<recordings folder>\bench_tests\` and is left out of the session list, the
integrity check, the water total, `sync_fit --all`, DLC and the training log. No
weight is asked. See ADR-0254.

- The switch is off each time Experiment Control opens, and can't be changed
  while a session records. After **Stop** the panel goes back to Experimental
  by itself (saving, video on) and a blue notice says so. Tick the switch
  again for another test (ADR-0316).
- **Save bundle** (next to the switch) can be unticked only for a bench test.
  An unsaved test shows **BENCH TEST — NOT SAVING SESSION** while it runs:
  live statistics only, no video, and nothing is kept after Stop. Use it for
  quick checks; leave Save bundle ticked when you may need the files.
  Unticking the switch or ticking Save again also turns Record video back on.
  If Start fails, your choices stay as they were for the retry.
- If the Animal ID is a real rat, Start asks first: **No** if this is the rat's
  real session (untick the switch), **Yes** only for a bench run. The question
  needs the roster (`animals.json`): on a PC that can't read it there is no
  question, so check the switch yourself.
- Don't move bench runs into `phase3_recordings`.

**Record video** (Session panel, same row) is on by default. Untick it before
Start to run without video, or untick and tick it during a session to stop
and restart filming. This changes only what is filmed: the session keeps its
id, plan, clock, trials and water, and the recording lists each stretch of
video. It goes back on after every Stop. If the Camera tab is recording on
its own, stop that first. While a session records, the Camera tab's own
Record button is locked; use **Record video** (ADR-0321).

**Gate 4-I:** use `000` on an empty maze. For the experimental save path
leave Bench **off**. In dev, close live programs first and use only the
isolated scratch folders. Audit saved bundles and run **Generate files**.
Check eligible experimental sessions in the scratch list and workbook
before exclusion; saved Bench sessions belong in neither. **Never add
scratch IDs to the live ignore list or edit the tested candidate.**

After the approved switch, record the separate **live** `000` IDs and
audit those bundles. Give only those verified live test IDs to the code
owner for separate cleanup in `host/session_ignore.json` after gate checks.
Keep the recordings. Regenerate and confirm the tests are excluded.

## Where Cohort 2 recordings go

Two settings, one for where the rig *writes* and one for where the Records
Manager *looks*:

1. **Where the rig writes:** Experiment Control, Session panel, **Storage...**,
   **Browse...** to the new cohort folder, for example
   `Z:\Ravi\<your cohort folder>`. Sessions go to
   `<that folder>\phase3_recordings`. This is saved in `host/rig_prefs.json` on
   this PC only.
2. **Where the Records Manager looks:** Records Manager, **Data management**
   tab, **Change folder...** under **Session search folders** (leave it
   following the rig's folder), and **Additional recording folders...** to
   keep `Z:\Ravi\phase3_recordings` listed as the read-only Cohort 1 archive.
   This is saved in `host/recordings_roots.json`; commit that file in the code
   repo.
3. Derived data (DeepLabCut output) goes to the folder in
   `host/derivatives_root.json` (`Z:\Ravi\derivatives` today). Change it by
   editing that file and committing it.

Steps 1 and 2 apply only to a launch without a profile. Under an experimenter
profile both folders come from the profile file and these controls are locked.

## Experimenter profiles

Choose the animal owner's profile in **T-maze** (ADR-0343). If covering for
someone else, keep their profile and set **Trainer** and **Editing as** to
your own initials. These fields initially show the profile, not the last
operator on the PC. This never transfers an animal. To change the profile
of a running application, finish the session, save edits and close it first.
The direct launchers remain available (`start_rig.bat --profile GY`, `start_records.bat --profile GY`;
setup in [day0-setup](day0-setup.md#experimenter-profiles)). The profile file
`host/experimenter_profiles/GY.json` names that person's recordings, scan and
archive folders ([config reference](config-reference.md#experimenter-profiles),
[ADR-0319](decisions/0319-experimenter-profiles.md)).

- **Registration:** in **Animal roster** select **New animal**, verify the
  prefilled **Animal owner**, enter the ID and applicable settings, then
  **Add to list** and **Save roster**. The pending list alone is not saved.
  Retire an animal by clearing **Active**, not by deleting its history.
- **Only your rats start.** Each rat's **experimenter** is set as **Animal
  owner** in the Records Manager's **Animal roster** tab. Under a profile, Start refuses a rat that has no
  experimenter or belongs to someone else. Dummy `000` and Bench runs are
  exempt. If you keep your own records instead of using the Records Manager,
  your rats' experimenter in `animals.json` must still be right, because the
  rig reads it at Start.
- **Records Manager under a profile** shows only your rats in Daily entry,
  Weight & water and Sessions. The Animal roster shows every rat so rats can
  be assigned; the roster, rig log and records history are shared by all
  experimenters, and **Editing as** names who made a change. Each profile
  keeps its own session list (in `host\data\phase3_recordings\<initials>\`),
  so the first time you open your Records Manager the list is empty and
  "updated" says never: press **Update session list & reports** (Data
  management) once. At Gate 4-I do this in RJ's Records Manager before
  comparing the session list with the pre-switch list (ADR-0325).
- **Without a profile** the rig uses the shared folders above, both windows
  say "No profile", and starting a rat that has an experimenter asks first.
- **A rat moving to another experimenter:** between sessions, the old owner
  changes its Animal owner in the Animal roster tab, and the new owner adds the old
  owner's `phase3_recordings` folder to `archives` in their profile file. Its
  earlier sessions stay where they were written, and the archive keeps its
  history and water figures complete. The same applies to a session whose
  rat was corrected to one of yours after it was recorded under another
  profile: until you add that folder to `archives`, the daily water view
  shows the known amounts but no remaining-supplement estimate, and says
  which session is missing.
- **Changing your folders:** edit your profile file, then restart the rig and
  the Records Manager. A broken profile file stops the launcher with a message;
  the rig never falls back to the shared folders.
- **Tracking set up for you (optional):** a `tracking_startup` block in your
  profile file can turn tracking on, load your model, start DLC-Live and put
  the task on the head when the rig opens
  ([config reference](config-reference.md#experimenter-profiles),
  [ADR-0335](decisions/0335-tracking-startup-per-experimenter.md)). Setup →
  Tracking then shows a **Tracking startup** box listing each step: loading,
  ready, or in red failed / not applied. You still grab the background and
  check the mask. Before **Start**, read the Session panel's **Task
  position** line: `head (CoM fallback)` means DLC-Live is ready and the task
  uses the head; `centre of mass (head requested, DLC-Live loading)` means
  wait for it if you want the head. Once the session starts the line says
  `locked until Stop`; `centre of mass (DLC-Live stopped)` means DLC-Live
  failed during the session. Starting any session or video, even briefly,
  cancels pending automatic setup. After Stop, check the model and tracking
  settings. If you want the head, wait for DLC-Live and tick **Use head for
  task** yourself before the next Start.

## Rig notes

- **Rig note...** (Session panel): anything about the rig rather than one rat,
  such as a hardware change, the room, bedding, noise, a procedure change, or a
  bug to fix. Leave **Rats** blank for all rats. It is saved to the records
  repo's rig log, and if a session is running its notes get a marker too.
- **Rig log** tab (Records Manager): review, edit and resolve those notes. Mark
  a bug **resolved** when it is fixed (**Mark as resolved**). **Review & commit
  records...** includes the rig log. If someone else saved the same note,
  copy your draft before reloading, then reconcile it with their changes.
  Drafts survive report updates but are not stored on disk.
- A note about one rat in one session goes in **Notes...** instead.
- Details: [ADR-0235](decisions/0235-rig-wide-notes-log.md).
