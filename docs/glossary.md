# Glossary

Plain-language definitions of technical terms that recur in this project's code,
comments, ADRs, and chat. The humans who own this code are not all trained in
computer science, so this is the canonical place to look a term up — and the
canonical place to *point to* instead of re-explaining a term in every document
(see the "Explain for a non-specialist audience" rule in
[`AGENTS.md`](../AGENTS.md)).

**Maintaining it:** keep entries short (a sentence or two, in plain language) and
add a term here when it starts recurring across the codebase rather than
re-defining it each time. Link the relevant ADR when one exists. Terms are listed
alphabetically.

---

### Actuation
Making the physical rig *do* something in response to a decision — firing a
reward valve, sounding a tone, sending a firmware command. In this code the
"actuation path" is the whole chain from *rat position/lick* → *decision* →
*hardware command*, and shortening its delay (latency) is a recurring goal.

### Amplitude modulation (SAM)
Making a sound's loudness rise and fall over time. *Sinusoidal* amplitude
modulation (SAM) does it smoothly, like a sine wave: SAM [white
noise](#white-noise) at 2 Hz swells and fades twice a second, at 32 Hz 32 times a
second. The *modulation rate* (2 or 32 Hz) is what tells the two noise cues
apart, not their pitch. *Depth* is how far the loudness dips: 100 % means it
falls all the way to silence. See ADR-0221. In Phase 3 the faster rate is
called FAST and the slower SLOW on screen, while the data still records them as
HIGH and LOW (FAST takes the HIGH tone's side; ADR-0222).

### Arm (arming)
Historical step that enabled automatic training separately from recording.
Only **Start session** activates a task, after confirming required files and
any requested video. A preview cannot deliver a reward. The older `armed` field is kept
for readers. See [ADR-0299](decisions/0299-start-only-activation.md) and
the [operator runbook](operator-runbook.md).

### Bench / test run
A session recorded only to test the rig (a dry run, a flash check, a demo,
hardware bring-up), not a rat's real session. Ticking the yellow **Bench / Test
Run** switch on the Session panel saves it to `bench_tests\` beside the real
recordings and labels it `test`, so the session list, integrity check, water
total and DLC leave it out. See ADR-0254 and
[`operator-runbook.md`](operator-runbook.md). With **Save bundle** unticked
it is an **unsaved bench test**: it runs in a temporary folder with no video,
shows "BENCH TEST — NOT SAVING SESSION" and leaves nothing after Stop. After
every Stop the panel returns to Experimental, saving, video on (ADR-0316).

### Benchmark (shaping)
A reference figure saved with a Guided or Independent shaping plan at Start,
initially at least 105 earned rewards within 45 training minutes. It is not a
limit and not a pass mark: the session summary shows how many earned rewards
fell in that window and how much of it was observed, and the operator decides
whether the rat moves on. See ADR-0310 and design §7.

### Behavioural mode (mode decomposition)
A named *style* of behaving that an animal falls into for a stretch of trials —
e.g. *disengaged*, *side-bias* (keeps picking one arm), *alternating* (keeps
switching arms), *lose-shift* / *win-stay* (reacts to the last outcome), or
*cue-following* (uses the tone). The longitudinal analysis assigns each rolling
window one dominant mode by simple, explicit rules (no model fitting), so the
label always traces back to one checkable number. This makes the ebb and flow of
strategies visible where a single accuracy number would hide it. See ADR-0112.

### Bleed (LED crosstalk)
Light from one board LED that shows up in the measurement of a neighbouring LED,
so the neighbour looks as if it changed when it did not. Written as a fraction of
the neighbour's own change: "L1 bleeds 37 % into `L0_b`" means that when L1
lights, the brightness measured at `L0_b` moves by 37 % of what it moves when L0
itself lights. It can also be negative, when the flash lands in the background
ring subtracted around the neighbour. Measured once per map build and stored in
`led_map.json` (ADR-0196).

### Bounded queue
A [queue](#queue) with a fixed maximum size. When it is full, new items are
**dropped** (and counted) instead of the queue growing without limit or the
producer having to wait. Used so a burst of camera frames can never stall the
tracking thread or exhaust memory. See ADR-0043.

### Broker
The small central process every tool connects to over the network. The firmware
talks to the broker; the GUIs are [TCP clients](#tcp-client--tcp) of it. It
fans one serial stream out to many readers so several programs can watch the rig
at once. See [`README.md`](../README.md).

### Callback
A function you hand to another piece of code to be called *later*, when something
happens — e.g. "call this function every time a new camera frame is ready." The
[fast view](#fast-view-vs-debounced-view) delivers frames by calling a callback.

### Camera layout
The Rig view arrangement chosen with `start_rig.bat --layout camera`: a large
camera picture with a side column (Readouts, Camera & tracking,
[Rig diagnostics](#rig-diagnostics), Behavior detail) and the session bar at
the bottom. The default "classic" layout keeps the maze schematic and tool
column. Both run the same session controls; the layout is chosen once at
launch. See ADR-0330.

### Change log (records)
An **append-only** file that records each edit to a data file as its own line
- who (operator), when, which file and row, which field, old value, new value -
and is never rewritten. It complements git: git keeps whole-file snapshots at the
moments someone commits, while the change log keeps per-cell attribution for
every save in between. The coordinated records keep one as
`records/animal/records_changes.csv` in the resources repo (ADR-0155). It is data
*about* the records, not a source of truth: if the log and a records file
disagree, the records file wins.

### Firmware clock segment
A stretch of a session during which the Arduino's millisecond clock ran without
restarting. A reboot or a mode switch sets that clock back to 0 and starts a
new segment, so the same ms value can occur once per segment. The
[clock fit](#clock-fit--drift) gives each segment its own offset and, from
`sync_fit` v5, lists where each one starts and ends (`segment_bounds`,
[ADR-0251](decisions/0251-clock-fit-segment-bounds.md)).

### Clock fit / drift
No two clocks tick at exactly the same speed, so the camera's clock, the
Arduino's `millis()`, the PC's wall clock and a neural recorder's sample counter
all slowly slide apart — that slide is **drift**. A **clock fit** is the straight
line `time_B = offset + rate * time_A` estimated from events seen in both streams
([fiducials](#fiducial)); the residuals (how far each event sits from the line)
tell you the alignment's precision. See
[`docs/design/cross-stream-sync-design.md`](design/cross-stream-sync-design.md).
The **drift rate** is quoted in **ppm** (parts per million): this rig's camera
clock runs ~27 ppm fast against the Arduino, i.e. ~27 µs gained per second
(~0.1 s per hour). It is a fixed property of that camera + Arduino pair, so a
session too short to measure it well borrows the rig's **typical rate**
(`host/sync_clock_rate.json`; ADR-0209).

### Constellation registration
Finding where a known, fixed pattern of points (the "constellation" — here the
indicator LEDs on the rig's flat electronics board) has landed in an image, by
fitting one rotation + shift (+ scale) to all of them at once rather than trusting
stored pixel positions. Lets the LED detector survive the board or camera being
nudged between sessions, and refuse loudly when it can't find the pattern. The
board is now registered on its persistent red/green [fiducial](#fiducial) LEDs,
with the LEDs' **colour** as a matching constraint (same-colour points only) so a
row of otherwise-identical LEDs can't line up shifted by one. See
[`docs/design/cross-stream-sync-design.md`](design/cross-stream-sync-design.md) §3.4,
ADR-0153.

### Convex hull
The smallest convex outline that encloses a set of points — imagine a rubber band
snapped around them. The board region-of-interest (ROI) is the convex hull of the
persistent red/green [fiducial](#fiducial) LEDs, grown outward by a margin; the
blinking channel LEDs are searched only inside it, so a hand or the rat moving
elsewhere on the maze can't flood the detector. See ADR-0153.

### Continued recording
A historical recording started again while the cued task kept running (no
longer possible since Start is the only activation). Its trial file repeats
the earlier recording's trials, so the session registry counts each repeated
trial and its water only in the earlier one and marks the later row in
`history_flag`. See ADR-0198, ADR-0311.

### Convolutional neural network (CNN)
A model that learns to read pictures. It slides many small learned filters (a few
pixels wide) over the image, combines what they find into coarser and coarser
maps, and ends with a few numbers - here the head, neck and tail-base positions
inside a 64x64 crop around the rat. It learns the filters from examples (frames
where DeepLabCut found the head), so it can use cues no hand-written rule
captures, such as the faint outline of a black head. The head-point network is
deliberately tiny so it runs on the rig PC's processor in a few milliseconds per
frame. See `tmaze.vision.head_learned`, and [ONNX](#onnx) for how it is shipped.

### Core (pure core) / shell (thin shell)
The project's main code-organization pattern. A **pure core** is logic written in
plain Python with no GUI, camera, or hardware — so it can be tested headlessly
(e.g. `rules_engine.py`, `maze_state.py`, `task_events.py`). A **thin shell** is
the thin layer around a core that wires it to the screen, camera, or serial port
(the `*_view.py` files). Keep logic in cores, not shells. See
[`CONTRIBUTING.md`](../CONTRIBUTING.md).

### Counter wraparound
A counter with a fixed number of digits starts again from the beginning when it
runs out, like a car odometer. The camera's frame number (`cam_block_id`) counts
1..65535 and then starts again at 1, about every 44 minutes at 25 fps, and it
does not restart when a recording starts, so any session can contain one. Code
that compares two frame numbers must count across the restart (modular
arithmetic), or "frame 1 after frame 65535" looks like going back in time
(ADR-0241). *Unwrapping* turns such a counter into one that never restarts, by
adding a full cycle (65535) at each restart (ADR-0250). Two files that unwrap
the same counter must start counting from the same frame, the *anchor*, or the
same frame can get different numbers; the video sidecar and the DLC head file
share one, written as `block_id_anchor` in each header (ADR-0252).

### Credential
A fact about *where the animal is in the current trip* that something must have
earned before it is allowed to happen — "this trip left the hub up the stem"
(`left_hub_via_stem`), or "this trip has run out via the stem" (`outbound_used_stem`).
Distinct from a [gate](#gate), which is about the rig being ready; a credential is
about the animal's route. They all come from one place, the task-event layer
(`host/tmaze/core/task_events.py`), so the two tones and the reward cannot disagree about
what a trip is. See ADR-0026, ADR-0061, ADR-0067.

### Cue set
The pair of sounds a cued session played, named by a word built from the
sound type and its two values, the HIGH cue first: `tone_8000_4000` (two
pitches, Hz) or `am_noise_32_2` (two noise modulation rates, Hz; HIGH = the
fast one). The same sounds always get the same word, so the session
registry's `cue_set` column can be filtered on it; the lookup table
`session_registry_cue_sets.csv` lists what each word means, one row per cue.
Which side each cue meant is not part of the set (rats can hear the same set
with the sides swapped). See ADR-0283.

### DAC
Digital-to-Analog Converter — the hardware that turns a digital number into an
analog voltage. Here it drives audio-tone output. "Host owns the DAC" means the
PC, not the firmware's own logic, is deciding what tone plays (the
[handshake](#handshake) that arranges this is the `CUE,VISION` / `CUE,BEAM`
exchange). See ADR-0044.

### CPU affinity / logical processor
A *logical processor* is one of the parallel workers Windows sees on the CPU
(this rig PC's CPU has 32; Task Manager numbers them from 0). A program's *CPU
affinity* is the list of logical processors Windows may run it on, and every
[thread](#thread) it starts inherits it. Rig programs set theirs to skip 10 and
11, the faulty core (ADR-0240).

### Daily water gap
Something the day's water calculation could not establish (a session's water
figure is missing, a delivery had no volume estimate or may or may not have
happened, the liquid is not stated, a cell is not a volume, a session's animal
is disputed, or there is no target). The known amounts are still shown, but the
remaining supplement is withheld: a missing figure is never counted as zero.
The Stop status line and the Records Manager show the reason in plain words
(ADR-0313). See ADR-0312 and `core/records/daily_water.py`.

### Daemon thread
A background [thread](#thread) that does not keep the program alive on its own —
when the main program exits, daemon threads are abandoned rather than blocking
shutdown. The actuation thread is a daemon so closing a tab can't hang the app.

### Debounce
Suppressing rapid flicker by requiring a change to persist before you accept it —
e.g. the rat must be seen in a new zone for several frames before the display
commits to it, so a single noisy position estimate doesn't make the readout
jump. Contrast the [fast view](#fast-view-vs-debounced-view). See ADR-0042.

### Delivery ledger
The session's list of every valve command the host tried, task and manual,
with what happened to it (sent, refused, failed or
[uncertain](#uncertain-write)) and the one board echo credited to it. An echo is
credited only when a single command fits it; otherwise it is left unmatched
rather than guessed. Written as `task/deliveries_<id>.csv`. See ADR-0307.

### Delivery record
What the session summary notes about the [delivery ledger](#delivery-ledger)
when it is closed at Stop: whether its last save worked, how many rows and
uncertain deliveries it held, and whether the summary's task water came from
it. A later reader compares the file on disk with this record; any mismatch,
or a missing or unreadable file, marks the session "may be missing
deliveries" and withholds the day's supplement estimate. See ADR-0313.

### DeepLabCut / DeepLabCut-Live
DeepLabCut (DLC) is a toolkit for training a network to find hand-labelled body
parts (nose, ears, head centre, neck, tail...) in video. Here it is trained
offline on frames labelled in the lab's DLC project. DeepLabCut-Live is its
companion library for running a trained network on frames as they arrive. It
needs older Python / numpy than the rig env, so on the rig it runs in a
separate [helper process](#helper-process) in the `dlclivegui` env (ADR-0224).
Each point it returns comes with a [likelihood](#likelihood-pcutoff).

### Derived data (pipeline, manifest, stale)
Results computed from the session bundles after the fact, such as DeepLabCut
tracking or movement measures. They live in their own folder tree
(`Z:\Ravi\derivatives\<pipeline>\<session_id>\`), never inside the bundles. A
*pipeline* is one tool with fixed settings; its name carries a version
(`dlc_best_iter1`), so a new model writes a new folder. Each session folder
holds a *manifest* (`manifest.json`), written last, that lists what went in
(the input files' sizes and dates) and what came out. A result is *stale*
when its inputs have changed since; *partial* when a run stopped before writing
the manifest. See ADR-0226 and `docs/derivatives_format.md`.

### Edge (rising / falling edge)
The *moment a state changes*, as opposed to the state itself. A "rising edge" is
the transition from off→on (e.g. a lick beam just became blocked; the gate just
opened); a "falling edge" is on→off. Much of the logic reacts to edges, not
levels, so an action fires once per event instead of every frame.

### Endogeneity
When a "predictor" you want to use to explain behaviour is itself partly *caused by*
that behaviour, so a correlation between them can't be read as one driving the
other. Example: the return cue an animal hears (`return_cue_played`) depends on
which arm it chose to come back through, so "does the return cue affect the next
choice" is entangled with the animal's own habits. The return-cue analysis controls
for prior choice/reward but stays *observational* — only a randomised return-cue
schedule could make it causal. See ADR-0112.

### Epoch
Which part of a recording day a session was, written into each bundle as its
`epoch` label: `pre_sleep` (the rat in the sleep box before the task), `task`
(the rat on the maze), `post_sleep` (back in the sleep box afterwards) or
`combined` (one recording covering several parts). Every Phase 3 session is
`task`; a bundle without the label is read as `task`. Two epochs of one day
share a [session group](#session-group). Not the same as a [trial
epoch](#trial-epoch-free--in-block--post-block). See ADR-0244.

### Event-triggered image (composite)
An average picture lined up on many repeats of one event: for every beam break
(say), take the video frames during the break minus the frames just before it,
and average over all the breaks. Anything that did not change at those moments
cancels out, so what is left is the LED that responds to that event. The
LED-map builder uses one per serial channel to find each channel's LED(s),
including ones that are almost always lit or only flash briefly (ADR-0196).

### Excursion event
One *outbound trip* the rat makes away from the hub, treated as a single logged
event. Most trips go up the central stem and become a scored trial, but the rat
also darts up a side arm without using the stem — a "non-stem" (denied) excursion
that never becomes a trial yet still carries behaviour (impulsive shortcut pulls,
a warming-up or tiring animal). The Phase 3 **excursion log** records every trip,
stem and non-stem, as its own timestamped row so both kinds are visible over
time, not just tallied at the end. See ADR-0109.

### Experimenter profile
The folders one person's recordings use, in
`host/experimenter_profiles/<INITIALS>.json`, applied when the rig or the
Records Manager is launched from **T-maze** or with `--profile <INITIALS>`
(ADR-0343). Select the **owner's** profile. The actual trainer and records
editor can be different people. Under a profile, Start allows only rats whose roster
`experimenter` is that person, and the Records Manager's daily views show only
their rats. It may also set up tracking when the rig opens (ADR-0335).
Always written "experimenter profile", because a plain "profile"
on this rig is a Rules shaping profile or a tracker profile. See ADR-0319.

### Fast view vs. debounced view
Two readings of the rat's position from the same camera stream. The **debounced
view** is smoothed for a stable display and analysis ([debounce](#debounce)). The
**fast view** reacts in ~1 frame, trading stability for speed, and is what the
reward/tone decisions use so they aren't delayed. See ADR-0042.

### Fiducial
A landmark that shows up in more than one data stream at the same instant, used
to line the streams up — like a clapperboard in film. On this rig: an LED flash
that is both in the video and the same electrical edge the Arduino timestamps;
later, a [sync barcode](#sync-barcode) seen by the Arduino, the camera and the
neural recorder. A second, *spatial* sense is now also in use: the board's
**persistent red/green LEDs** are visual fiducials — always-on landmarks whose
[convex hull](#convex-hull) defines the board ROI and whose pattern gives the
board's pose (position/orientation) each session. The session manifest's
`fiducial.method` names which alignment a session used (`host-t0` today; `led-fit`
once the sync fit is registered). See ADR-0048, ADR-0124, ADR-0153.

### File stamp
A note of what a settings file looked like when a program read it: its
last-changed time and a fingerprint of its contents (a short code that changes
whenever the content does). Start checks that the inputs still match the
preview, including `animals.json` and `reward_calibration.csv`. Re-saving
identical bytes is not a change. See ADR-0295 and ADR-0299.

### Firmware
The program running *on the microcontroller* (the Arduino/Due in the rig), as
opposed to the "host" software running on the PC. It reads sensors and drives
valves/tones in real time. See [`firmware/README.md`](../firmware/README.md).

### Flush line
The **Setup → Valves & cues** button that opens the center R2 valve once, for
its own width (at most 5000 ms), to prime the line with sucrose or clean it
with ethanol. Only outside sessions; nothing records it, and it is not
counted in the reward totals. "Commanded" does not mean liquid flowed. See
ADR-0333.

### Forward-compatible
Older code that safely handles data written by newer code: it keeps fields it
does not understand instead of deleting them. The `animals.json` roster writer
is forward-compatible, so a rig still on older code (before a gate, or after a
rollback) does not erase newer per-rat fields when it saves. See ADR-0242.

### Free Roam
The firmware mode the rig runs in for every session today: the Due reports beams
and licks and opens valves and plays cues only when the PC tells it to (the PC
runs the task). Selected with the **Free Roam** button on the Rig view, which is
locked while a session records because switching restarts the Due's
[session clock](#session-clock). The older firmware-run "Full task" mode is no
longer offered. See ADR-0239 and ADR-0245.

### FSM (finite state machine)
A way of describing behavior as a set of named **states** with defined
transitions between them (e.g. the tracker's `ACQUIRING → TRACKING → COASTING →
LOST`). At any moment the system is in exactly one state, which determines what it
does next.

### Gate
A condition that must be true before something is allowed to happen. The
"actuation gate" folds together several safety checks — recording active, firmware in the
right mode, tracking running, calibration present — into one `gate_open`
true/false. Nothing fires while the gate is closed. See ADR-0043.

A second sense, in the handover work: a *switchover gate* is the planned moment
new code from the [worktree](#worktree) is merged into the live checkout the rig
runs from, after a dry run. Each one first tags the commit the rig was running
as `pre-gate-<name>` (Gate 4-I: `pre-gate-4-i`) to roll back to (see
[`operator-runbook.md`](operator-runbook.md#roll-back-the-rig-code-after-a-gate),
ADR-0325).

### Handshake
A short exchange of messages by which two parties agree to switch modes or hand
over control — here, the host and firmware swapping who owns the [DAC](#dac) at
the start/end of a task (`CUE,VISION` … `CUE,BEAM`). See ADR-0044.

### Head direction
Which way the rat's head points, as an angle - not the same as which way its
body points or which way it is moving (a rat can look sideways while walking
straight). Measured from the neck to the head centre (the middle of nose and
ears; the nose alone is harder to place on a black head, so it gives more
large errors), in degrees, in the video image's own axes: 0 = toward the right edge of the image, 90 = toward the
**bottom** (image rows count downward), 180 / -180 = toward the left edge.
Angle errors are the smaller way round the circle, so 170 and -170 differ by
20, not 340. See `tmaze.vision.head_learned.head_direction_deg`.

### Helper process
A second program the rig GUI starts and talks to over a local network
connection (127.0.0.1, i.e. this PC only), used when some work needs software
that can't live in the rig env. The [DeepLabCut-Live](#deeplabcut--deeplabcut-live)
head preview runs this way: the GUI sends each frame's crop and gets the body
parts back. If the helper crashes or stops answering, only that feature
switches off; the GUI and the task carry on. See ADR-0224.

### Hot path
The code that runs *most often* — here, the work done on **every camera frame**,
tens of times per second. Anything added to the hot path (even a tiny delay)
multiplies by the frame rate, so it is kept as lean as possible.

### Hysteresis (thresholding)
Using *two* thresholds instead of one to decide on/off: a signal must climb above
the higher one to count as ON and fall below the lower one to count as OFF, so a
value hovering near a single threshold cannot flicker between states. The sync
core turns an LED's per-frame brightness into lit/dark spans this way (levels at
40 % and 60 % of the trace's min-to-max range); the maze-state estimator's
min-dwell is the same idea applied to time. See `host/tmaze/core/sync/spans.py`.

### Idempotent rebuild
A regeneration step you can run any number of times and always get the same
result — because it *re-derives everything from scratch* rather than adding to
what's already there. The session registry (`build_session_registry.py`) re-scans
every bundle each run, so re-running it after another session (or twice by
mistake) never double-counts. Contrast an "append" step, whose output depends on
how many times it ran. See ADR-0081.

### Inspected trial (Metrics cursor)
The trial picked by clicking any plot on the Metrics tab. A dashed line marks
it in the traces and the choice raster at once, and the line under the traces
lists what was recorded at it (cue, choice, outcome, the rolling rates and
their window, non-stem trips before it). Clicking it again, or **Clear**,
removes it. The plots share one trial axis, so the line is at the same place
in each. Changes that line up are shown side by side, not as cause and effect.
See ADR-0338.

### Inter-trial interval (ITI)
The gap between one trial ending and the next beginning — here the *dead time*
from the rat closing a trial's loop back at the hub (`trial_end`) to it next
setting off up the stem to start the next one (`trial_start`). A rising rolling
median ITI is the main sign a rat is **disengaging** (losing motivation): it
stops initiating trials. The live "Metrics" trace panel plots it with a
configurable threshold line (default 45 s, matching the offline mode labeler).
See ADR-0114 and [rolling window](#rolling-window-trace).

### Interrupted attempt
A trial attempt that stopped before it finished (Pause, Skip, a fault or Stop).
The trial file's `ended_by`, `interrupt_iso`, `interrupt_stage` and
`interrupt_cause` say when, where (before the choice, during the return, or
during collection) and why. It describes how the attempt ended, not whether the
choice was right: an unscored attempt is not an error, and the interruption time
is never an observed return to the hub. Pause and Stop fill these labels; a trial
paused before its choice re-runs as a new attempt (`edit` = `pause`) after the
rat's next fresh departure. See ADR-0302 and ADR-0303.

### Intervention tag
A short, reusable label the operator applies to a [stamped note
entry](#stamped-note-entry) to mark a recurring human action during a session —
e.g. "non-stem dissuasion" or "lift-backs". The set of tags is *user-defined*
(you create/rename/delete them) and persists across sessions in
`host/note_tags.json`, so the same interventions are recorded consistently and
can be compared across sessions later. A tag can be a *counter* (each press
records a `+1`). See ADR-0074.

### Latency
The delay between a cause and its effect — e.g. between the rat entering a zone
and the reward firing. A lot of the design exists to reduce actuation latency.

### Likelihood (pcutoff)
[DeepLabCut](#deeplabcut--deeplabcut-live)'s own confidence (0 to 1) that a
body part is where it put it. The *pcutoff* is the value below which a point is
not trusted; the rig uses DeepLabCut's usual 0.6. In the DLC head file a frame
is `ok` when the head centre's likelihood is at least the pcutoff, `low` when
it is below (the point is still written, so it can be judged later).

### Liveness probe
A message sent *just to check the other side is still alive*, when silence alone
would be ambiguous. The [broker](#broker) sends the firmware a `STATUS` after ten
seconds of quiet: a healthy board answers, so no answer means it has stopped
running. Needed because silence is normal here — a resting rat breaks no beams,
so the rig can legitimately say nothing for minutes. See ADR-0062 and
[watchdog](#watchdog).

### Lock
A concurrency tool that lets only **one [thread](#thread) at a time** into a
section of code that touches shared data. Other threads must wait. Locks make
shared data safe but cost time, so this code avoids putting a lock on the
[hot path](#hot-path) by routing all work through a single thread instead. See
ADR-0043 and [race condition](#race-condition--torn-state).

### Logistic regression (choice model)
A standard statistical fit for a yes/no outcome: it weighs several inputs and
returns how strongly each pushes the outcome one way. Here the outcome is
"chose LEFT vs RIGHT" and the inputs are the current cue and the recent history
(the previous choice, whether it was rewarded, the previous return cue). The
fitted *weight* on the cue, tracked across sessions, is a direct read of "is the
animal starting to use the tone?" — the cue weight climbing above the
history weights is the emergence signature a single accuracy number hides. See
ADR-0112.

### Machine-local settings (`machine_local.json`)
A small settings file that git ignores, so it stays on one PC. It holds what
differs between machines: where a Python environment is installed, and which
CPU cores to avoid. Settings that change what a session records are never put
there. See [`day0-setup.md`](day0-setup.md) and ADR-0258.

### Mark moment
The Session panel button (same as Ctrl+Shift+N) that saves an empty,
timestamped [stamped note](#stamped-note-entry) at once, with the trial in
progress during a cued session. Describe it later in **Notes...**; editing
keeps the original time. The Metrics tab's session strip has the same button.
See ADR-0329, 0338.

### Medial axis / skeleton (spine)
The centre line of a shape: the points that sit exactly midway between two
edges, each with the radius of the largest circle that fits inside the shape
there. For the rat's blob it is a thin line running from tail tip to front end;
the circles are small along the tail and large over the body, which is how
`tmaze.vision.head_point` tells which end is the tail. Computed as a 1-pixel
*skeleton* (by repeatedly peeling pixels off the outline, "thinning") plus a
*distance transform* (each pixel's distance to the nearest edge). The skeleton
sprouts side branches at legs and ragged edges, so only its longest path - the
**spine** - is kept.

### Median background
A picture of the empty rig built from frames of a recording that has the rat in
it: for every pixel, take the middle value (the *median*) of that pixel across
many frames spread over the session. The rat covers any one spot in only a few of
those frames, so the middle value is the empty floor. A plain average would leave
a faint "ghost" of the rat. The tracker compares each frame against this picture
to find what moved. The offline tracker builds one when a session has no saved
background (ADR-0211).

### Warm-up (tracking)
Frames the tracker processes *before* the ones you look at or save, so it has
already found the rat and settled its smoothing. The tracker remembers where the
rat just was, so its answer on a frame depends on the frames before it; starting
cold on a frame can give a different (worse) answer than the live run did. The
offline tracker's `--warmup-frames` and the workbench's jump-to-frame both
re-track a stretch before the target (default 150 frames in the workbench;
ADR-0214).

### Noise floor (video)
How much a pixel's brightness wanders when *nothing* is happening — here mostly
video-compression noise, ~25 grey levels (of 255) in the "brightest ever minus
typical" image of the board at the rig's H.264 setting. Anything blinking must
stand clearly above it (the LEDs reach 80–190), so the LED detector reports the
floor with every run: if a future recording setting lifts it toward the blob
threshold, that number is the warning. See `tmaze/vision/led_detector.py`.

### ONNX
A standard file format for a trained network (`.onnx`). It lets a network be
trained with one toolkit (here PyTorch, in the `DEEPLABCUT` conda env) and run
with another (here OpenCV's `cv2.dnn`, already part of the rig env), so the rig
needs no extra install to use the [CNN](#convolutional-neural-network-cnn).
The file holds only the network; the crop settings it expects are stored next
to it in a `.json` file and checked when it is loaded.

### One-active group (LED sync)
A set of serial channels of which at most one can be active at a time: one rat
cannot break two beams, or lick two ports, at the same instant, and the firmware
never opens two reward valves at once. Listed under `exclusive_groups` in
`host/led_board_layout.json` (`beams`, `licks`, `rewards`). On every frame the LED
sync keeps only the group's strongest channel active and returns the others' LEDs
to rest, so [bleed](#bleed-led-crosstalk) from the active channel is not read as a
second event. Remove a group when the premise stops holding (e.g. two animals).
See ADR-0201, ADR-0203.

### Path rebasing
Fixing a file path that was saved on another computer or in another folder.
Cohort 1 manifests list each file by its full path on the rig PC; for a copy on
the archive drive you keep the part after the session-id folder and attach it
to the folder you are actually reading. Manifests from schema 6 on store paths
relative to the bundle folder and need no rebasing. See
[`bundle-data-dictionary.md`](bundle-data-dictionary.md) (Trap 4) and ADR-0249.

### Persistence image (video)
The mirror of the [noise-floor](#noise-floor-video) idea used to find the *steady*
LEDs. For each pixel, take a **low percentile** (e.g. the 10th) over sampled
frames of its colour-ness — how red (`R−max(G,B)`) or green (`G−max(R,B)`) it is.
A [fiducial](#fiducial) LED that is on in nearly every frame scores high even at
that low percentile; a dot lit only briefly (a hand, the rat) is dark most of the
time and scores low; a neutral/white [retroreflective marker](#retroreflective-marker)
has `R≈G≈B` and scores ≈0. This is how the persistent red/green fiducials are
detected — invisible to the blink detector, which sees only *changes*. See
ADR-0153.

### Poll / poll loop
Repeatedly checking or doing something on a timer, rather than reacting to an
event. The GUI runs a "Tk poll" roughly every 100 ms to refresh status and hand
the actuation thread a fresh [snapshot](#snapshot). Polling is simple but adds up
to a poll-interval of delay, which is why the fast/hot path avoids it.

### Precision / recall (LED binding)
Two fractions that describe how well a blinking LED lines up with a serial
channel. *Precision*: of the LED's blinks, how many coincide with an event of
that channel — this answers "which wire is the LED on?" and is the sync core's
binding *score*. *Recall*: of the channel's visible events, how many the LED
was seen blinking for — this measures how much the camera catches (it misses
most licks, since they are faster than a frame or two) and is reported as
coverage, not folded into the score. See `host/tmaze/core/sync/matching.py`.

### Preset (cued)
A small named block of cued-task settings in `host/phase3_presets.json`: the
sound pair, the probe window and length, and the session limit. A rat's
`task_preset` cell in the roster (`animals.json`) names one; for that rat's
sessions the preset's values replace the matching ones of `host/phase3.json`,
which is itself never edited. A rat with a blank cell runs on `phase3.json`
alone. Presets are named by the experimenter (often one per rat); two templates
ship to copy from. Phase 3 applies the preset at Start and records it
in the session's bundle. See [ADR-0274](decisions/0274-per-rat-cued-presets.md)
and [ADR-0275](decisions/0275-cued-presets-applied-shown-and-recorded-at-arm.md).

### Probe block
A short run of **unrewarded** trials dropped into an otherwise normal Phase 3
session: the cue plays and the choice is scored as usual, but no reward is
delivered. Comparing accuracy under a probe (what the animal *knows* — its latent
cue→action map) against its reinforced accuracy (what it *expresses* when paid)
separates knowledge from reward-driven engagement — the acquisition/expression
dissociation of Drieu et al. 2025. Like an [intervention block](#intervention-tag)
it is *inserted on top of* the counterbalanced schedule (it doesn't consume the
seed-deterministic left/right spine) and it is internally 5/5 balanced, but it is
orthogonal to the debias/alternation corrections and takes priority over them.
A probe fires **automatically**. The plan draws a start trial in each enabled
window (one draw in 40–100 for an auditory pilot). The first correct normal
choice **at or after the draw**, even beyond the window, has its reward withheld
([ADR-0233](decisions/0233-probe-random-start-in-initiation-window.md)). This **trigger** trial (`probe_trigger`)
starts an unrewarded block of `block_len`
(default 10) trials — so the unrewarded run is `block_len + 1` (11) trials. That
block is internally 5/5 counterbalanced and honours the session's anti-bias run
caps (`max_same_run`/`max_alt_run`), so it is never more biased than the main
schedule ([ADR-0138](decisions/0138-probe-block-honors-session-run-caps.md)). The
trigger trial is always correct by construction, so it is kept out of the probe
accuracy read-out (but still shown as a probe trial). There is no manual start, but a
single control-bar toggle can turn probes **off** (and back on) mid-session: off stops
any further window from firing and aborts a running block, so the experimenter can call
off probes after a session has started. Pause preserves progress; a new session
starts from the procedure again. Each probe is marked by the
`probe` column in the log and excluded from reinforced accuracy everywhere; a
mid-session disable is recorded in the session notes and flagged in the CSV header so
the saved data shows it. See
[ADR-0115](decisions/0115-phase3-unrewarded-probe-blocks.md) (why),
[ADR-0134](decisions/0134-probe-correct-choice-trigger.md) (the correct-choice
trigger), and [ADR-0137](decisions/0137-probe-mid-session-disable.md) (the mid-session
on/off toggle).

### Protocol
The agreed format of the messages between firmware and host — the
`<ms>,<TYPE>,<payload…>` serial lines and what each field means. Parsed in one
place (`protocol.py`). See [`firmware/PROTOCOL.md`](../firmware/PROTOCOL.md).

### Pseudo-random number generator (PRNG)
A short formula that produces a long sequence of numbers that look random but
are fully determined by a starting value, the *seed*: the same seed always gives
the same sequence. That is what makes a "random" trial order, or a burst of
[white noise](#white-noise), reproducible offline from one logged number. The
firmware uses one PRNG for the trial sequence and RETURN cue, and a separate
*xorshift32* generator (a few bit-shifts per number, cheap enough to run 80,000
times a second) for the noise cue. See ADR-0221.

### Queue
A first-in-first-out hand-off buffer between threads: one thread *puts* items in,
another *takes* them out in order. It is the thread-safe meeting point that lets
producers (camera, serial reader) pass work to the single actuation
[thread](#thread). See also [bounded queue](#bounded-queue).

### Rate-limited log
A console message that is printed the first time something happens and then at
most once per fixed interval (here 30 s), with a count of the repeats left out.
It keeps an error that repeats on every camera frame from flooding the window
while still showing that it continues. See ADR-0255.

### Race condition / torn state
A bug that appears only with unlucky *timing*: two [threads](#thread) touch the
same data at once and their steps interleave, leaving it half-updated and
inconsistent ("torn"). It may work thousands of times and corrupt on the one bad
interleaving, which makes it hard to reproduce. Avoided here by never letting two
threads call the same core (see [lock](#lock), [thread](#thread)). See ADR-0043.

### Receipt time
When the PC *received* a serial line, taken by the reader thread before the
screen code handles it. The trial file's `lick_time_iso` is a receipt time (the
same stamp as the serial capture), unlike the other `*_iso` columns, which are
the time the host *decided* something. A lick received before the reward command
cannot be that reward's collection, however late the task handled it. See
ADR-0302.

### Reconcile (bundle audit)
Check that two records of the *same* events agree. One session writes each
reward three times: as a trial-CSV row, as a `REWARD` line in the serial log,
and as a count in the summary. If the counts differ, something was lost or
duplicated. The bundle audit reconciles rewards, cues, licks and trial counts
this way. See ADR-0204.

### Reference (ghost) trace
A faded, dashed line on the Metrics tab showing a *past* session of the same rat
drawn behind the live traces, so today's run can be compared against an earlier
one (is the [inter-trial interval](#inter-trial-interval-iti) climbing sooner than
last time? did accuracy settle lower after a config change?). The old session's
recorded CSV is read back into the same [snapshot](#snapshot) shape and run
through the *same* trace computation as the live line, so the two are directly
comparable; a caption flags any run-config differences between them. See ADR-0117.
The offline tracker workbench uses "ghost" the same way for positions: the live
track recorded with the video (a cyan cross) and an earlier offline run (a magenta
circle) drawn over the frame beside the current tracking (ADR-0216).

### Retroreflective marker
A small patch of material that bounces light straight back at its source, so it
shows up bright under the rig's lighting. A ring of them has been stuck around the
electronics board's border. They are **not** used by the sync detector (it keys on
the LEDs' colour, and markers are colour-neutral); they are a **physical QA
reference** — the operator eyeballs the debug overlay to confirm the LED-derived
board ROI lands inside the marker corners. A repeatable placement scheme is
deferred (FW-0059). See ADR-0153.

### Retired rat
A rat marked `active: false` in `animals.json`, usually because its cohort has
finished. It is not deleted: old sessions and the offline DeepLabCut tool still
look it up by id. It is only left out of the daily checks (the Records Manager's
"not logged today" alarms and Daily dropdowns), and Session Start warns if it is
used. Untick "Active" on the Roster tab to retire a rat (ADR-0242).

### Reward event
One reward the task granted and sent: an earned reward or the shaping
profile's free reward. Its lick top-ups belong to it and are not new events;
manual presses are never events. A Rules Shaping limit counts events, not
valve openings, and only those on the center port's R2 valve. A reward whose
command failed or was uncertain is not an event. See
[delivery ledger](#delivery-ledger), ADR-0308, ADR-0309.

### Rig log
The list of notes about the rig or lab environment rather than one session or one
rat: bugs to fix, hardware problems, environment changes, procedure changes,
general observations. Kept in `records/rig/rig_log.jsonl` in the resources repo.
Each note has a category, an open/resolved status, and the period it applies to
(start, optional end); a note is linked to every session that overlaps that
period, whenever it was typed (ADR-0235).

### Rig diagnostics
In the [camera layout](#camera-layout), the side panel holding the classic
layout's tool column: maze schematic, **Solenoid test** (hand rewards),
reward and lick totals, **Training mode** (Free Roam) and the audio cue test.
See ADR-0330.

### Ridge regression
A straight-line (linear) fit from several inputs to several outputs, with a
small penalty on large weights so it doesn't lean too hard on any one input
when the inputs overlap or the data are noisy. The head-point ridge maps a few
numbers about the blob's shape and motion (where the shape rule puts the head,
the tail, which way the rat is moving) to the head position DeepLabCut found.
It is fast and easy to inspect, but it can only combine what the shape rule
already measured. See `tmaze.vision.head_learned`.

### Robust fit (Theil–Sen)
A way of fitting a straight line that a few wildly wrong points cannot pull off
course: take the slope between every pair of points and use the *median* slope
(then the median intercept), instead of least squares, which lets one outlier
drag the whole line. The sync core's [clock fit](#clock-fit--drift) uses it so a
handful of mis-matched LED/serial pairs do not bias the camera-vs-Arduino line.
See `docs/design/cross-stream-sync-design.md` §3.5.

### Rollback binary
A saved copy of a firmware build that is known to work, kept so the Due can be
put back the way it was if a new firmware misbehaves. `firmware/flash_due.ps1`
keeps every build it makes under `firmware/builds/`, but a build counts as a
trusted rollback only after a dummy `000` session has run on it; keep that one
outside the checkout. See ADR-0247.

### Rolling window (trace)
Instead of one number per session, compute a rate over the most recent *N* trials
and slide that window forward trial by trial, giving a *trace* that shows the rate
rising and falling within and across sessions. The longitudinal analysis uses
rolling windows (default 20 completed trials) for every strategy rate, so a mode
that lasts a few dozen trials is visible rather than averaged away. See ADR-0112.

### Snapshot
An immutable (unchangeable) copy of some state, taken at one instant and handed
off whole. The Tk [poll](#poll--poll-loop) publishes a "gate snapshot" that the
actuation [thread](#thread) reads all at once, so the thread never sees a
half-updated mix of GUI values. See ADR-0043.

### Source of truth
The one file that *owns* a piece of data; everything else is derived from it and
must never silently disagree. For the lab records these are the diffable CSV/JSON
files — `animals.json` (identity), `daily_log.csv` (daily husbandry),
`session_annotations.csv` (per-session notes) — while the Excel workbooks are
*generated views / hand-editable fallbacks* reconciled back by an
[upsert](#upsert-keyed-merge). Keeping a single source of truth is what lets the
rig, the builders, and the [Records Manager](#tk--tkinter) GUI all read the same
data without it drifting apart. See ADR-0076, ADR-0085.

### Span (sync)
"Channel X was in state Y from t0 to t1" — the one shape both streams are reduced
to before they are compared: a beam that read `S,2,0` then `S,2,1` gives a span
of `S2=0`; an LED that went dark then lit again gives a *dark* span. Each span
carries the PC wall-clock time at both edges (for finding candidates) and the
stream's own clock (firmware ms, camera ticks) for the [clock fit](#clock-fit--drift).
Matching spans rather than single edges — both ends must agree — is what tells
apart beams crossed within a few hundred ms of each other. See
`host/tmaze/core/sync/spans.py`.

### Sidecar (camera sidecar)
The CSV file saved next to a session's video (`video/<session_id>.csv`), one row
per saved frame: when the frame was grabbed, the camera's own frame counter and
clock, the tracker's latest position (`track_*`), and, when head
tracking is on, the learned head points (`head_*`, ADR-0220). Its `#` lines at
the top describe the recording (size, codec, background image, head model). It
is what ties a video frame to the other streams. See ADR-0040, ADR-0182.

### Similarity transform
The simplest way one flat shape can move in a picture without distorting: a
rotation, a shift, and one uniform scale factor (four numbers). It is what a
fixed camera sees when a flat board is nudged, so it is the transform
[constellation registration](#constellation-registration) fits between the stored
LED positions and this session's blobs; the leftover distance between the two
point sets after the fit (the *residual*) says how well the pattern was found.
See `register` in `tmaze/vision/led_detector.py`.

### Stamped note entry
One operator observation recorded as a *timestamped event* rather than a line in
a free-text blob: it carries when it happened (wall-clock time + the steady
[monotonic](#session-clock) clock the other streams use) and which Phase 3 trial
was in progress, plus the note text and an optional [intervention
tag](#intervention-tag). Entries are saved to `summary/notes_<id>.jsonl` as they
are added/edited/deleted (so they survive a crash) and folded into the session
summary. Storing notes as timed events — not a paragraph — lets them line up with
the behavior/video/neural data on the one shared timeline. See ADR-0074 (timeline
rationale: ADR-0048).

### Sync barcode
A pseudorandom on/off pattern on one digital line that encodes a sequence number
and repeats every few seconds. Because each repeat is unique, a decoder can match
the *same* code in every stream that recorded the line (neural digital input,
camera LED, serial echo) even if some frames were dropped — a self-identifying
[fiducial](#fiducial) that does not depend on the animal doing anything. The
standard Allen / Open Ephys form is 32 bits at 10 ms per bit; a camera needs a
slower variant. See FW-0018.

### Task position (CoM fallback)
The single point the task treats as "where the rat is": the cue trigger, the
maze zones, the behaviour stats and the state log all read it. By default it is
the tracker's centre of mass (CoM, the middle of the body blob). With the
Tracking tab's "Use head for task" switch on it is
[DeepLabCut-Live](#deeplabcut--deeplabcut-live)'s head centre instead, and the
CoM becomes the *fallback*: the point used when the preferred one is missing.
If DLC has no trusted head point, the last one is kept for a moment (0.15 s),
then the CoM takes over. Every video frame records which source was used
(`task_src` in the video sidecar). See ADR-0230.

### Task interface
The one written list of questions the Session panel asks a task tab while it
records a session: which plan is ready, which run can act, where its file is, what
settings ran, what goes into the summary. Every task tab (Phase 3 Cued, Rules
Shaping) answers all of them, with an empty answer when it has nothing to say;
a "no task" stand-in answers for a tab that is not there. In Python it is a
`Protocol`, `SessionTask` in `core/session/task_interface.py`. See ADR-0265.

### TCP client / TCP
TCP is a standard way for programs to talk over a network connection. A "TCP
client" here is a tool (a GUI) that connects to the [broker](#broker) to send
commands and receive the rig's data stream. See [`README.md`](../README.md).

### Thread
An independent line of execution running *at the same time* as others inside one
program. This app has several: a **tracking worker** (finds the rat in each
frame), a **serial/Tk thread** (reads firmware lines and drives the GUI), and a
dedicated **actuation thread** (makes reward/tone decisions). Concurrency between
them is the reason [locks](#lock), [queues](#queue), and
[snapshots](#snapshot) exist. See ADR-0043.

### Session bundle
The folder one recorded session leaves on disk, named `<animal>_<YYYYMMDD_HHMMSS>`:
the manifest `session_<id>.json` plus `task/`, `serial/`, `video/`, `config/`,
`summary/` and, after the clock fit, `sync/`. What each file holds and how to
read it safely is in [`bundle-data-dictionary.md`](bundle-data-dictionary.md).
See ADR-0049.

### Session clock
The number at the start of every firmware line (`<ms>,<TYPE>,...`). It counts
milliseconds since the *session* began — `millis() - session.startMs` — which is
not the same as how long the board has been powered: it starts when the firmware
stops waiting for the PC to open the port, and **restarts on a MODE switch**. The
board's true uptime is never sent. Worth remembering when comparing timestamps
across a reconnect or a mode change. See ADR-0064.

### Session cap (soft cap)
The first enabled count or time limit ends training, not recording.
The clock runs from Start, including placement and idle time, minus pauses.
Only the current trial or reward visit can finish. If interrupted after the
limit, it cannot restart. At `CAP REACHED`, remove the rat and press Stop.

- **Phase 3:** the base `phase3.json` and auditory pilots use 120 scored
  non-probe trials or 60 training minutes. Neither the trigger nor the
  following probes count. Check the preview: other presets can differ.
- **Shaping:** Habituation uses 20 minutes only. Guided and Independent
  use 150 sent reward events or 45 training minutes. A free reward counts
  toward the cap but not the [benchmark](#benchmark-shaping). Neither
  top-ups nor manual presses advance either count (ADR-0309).

### Session group
The label that links the sessions one rat recorded on one day, such as the
pre-sleep, task and post-sleep [epochs](#epoch) of an ephys day. It is
`<animal>_<YYYYMMDD>`, made from the session id at Start and never typed by
hand. The records check uses it to tell planned back-to-back epochs (same
group, different epoch) from a restarted session (same group, same epoch).
Bundles from before ADR-0244 have no group.

### Session mode
What kind of session a bundle holds, written as its `session_mode` label:
`phase3` (the cued Phase 3 task), `rules` (Rules Shaping, Phase 1/2), `free`
(a Free Recording: the rat on the maze with no task, water only by hand) or
`passive` (camera and serial only, no task, e.g. the sleep box). It decides what
the bundle checker expects to find and which offline tools process the bundle
(a Passive session is never sent to the maze DeepLabCut model; a Free
Recording is, like a task session). A bundle without the label is a Phase 3
session. On the rig the mode follows the procedure chosen in the Task tab's
**Procedure** list (`Shaping: ...`, `Cued: ...` or `Free recording`), fixed
from Start to Stop. See ADR-0244, ADR-0245, ADR-0284, ADR-0332.

### Session registry
One table that folds *every* recording into rows so sessions can be compared and
filtered at a glance — one row per session with its husbandry context (weight,
% baseline), behaviour (accuracy, side bias, excursions), the four water figures,
and per-[tag](#intervention-tag) counts. Built by an [idempotent
rebuild](#idempotent-rebuild) (`build_session_registry.py`) that reads each
bundle's already-captured files and writes `session_registry.csv` (+ the
[tidy](#tidy-long-format) `session_registry_tags.csv` and the
[cue-set](#cue-set) lookup table `session_registry_cue_sets.csv`) under the
recordings root. It is the analysis entry point; see
[docs/records-schema.md](records-schema.md) for the columns and ADR-0081.
The Records Manager calls it the **session list**. It is **behind** (shown
as "list behind") when recordings on disk are not in it yet; a day's water
total is then withheld until **Update session list & reports** rebuilds it
(ADR-0337). "Not re-read" means the window last checked the recording
folders on or before that day, so it cannot tell yet; **Re-read
recordings** checks again.

### Settings from (Files / Tab)
Older recordings show which of two sources supplied their settings:
**Files** (saved values) or **Tab** (editor values). The bundle's
`config/session_settings_used.json`
records which position was used and, for each setting, where its value came
from. See [ADR-0278](decisions/0278-settings-core-files-or-tab.md),
[ADR-0279](decisions/0279-phase3-tab-settings-switch.md) (Phase 3) and
[ADR-0281](decisions/0281-rules-tab-settings-switch.md) (Rules).

### Tidy (long) format
A table shaped so each row is one observation with its labels, rather than
spreading values across many columns ("wide"). The tag tallies ship in a tidy
`session_registry_tags.csv` (`session_id, tag, count` — one row per tag press
total) because the [tag](#intervention-tag) vocabulary is user-editable, so a
fixed set of wide `tag_*` columns would change shape every time someone adds a
tag. The registry still *also* offers wide `tag_*` columns as a convenience,
derived from the current vocabulary at build time. See ADR-0081.

### Tk / tkinter
Python's built-in GUI toolkit, used for all the on-screen windows and tabs. "The
Tk thread" is the thread that owns the GUI; GUI objects must only be touched from
it, which is why cross-thread hand-offs use [snapshots](#snapshot).

### Tracking file
`tracking/<id>_tracking.csv` in a recording folder (format 12 on): one row for
every position the tracker computed between Start and Stop, whether or not
video was being saved. A row names the video segment and frame it appears in
only when the video confirmed saving that exact frame; otherwise those two
cells are blank. With tracking switched off the file has only its header. See
ADR-0315.

### Training clock
The time a session's limit is judged against: minutes since **Start**, minus
paused time. Placing the rat counts. Once a count or time limit fires it stays
fired; Resume cannot reopen training. Not the firmware's *session clock*. See
ADR-0300.

### Pause (training Pause)
Stops the task at once but not the recording: cues stop, scoring stops, unsent
automatic rewards and top-ups are dropped (never replayed) and tracking, logging
and video go on. Paused time is not training time. Works on both the cued task
and Rules Shaping. See ADR-0301.

### Protective pause
A **Pause** the rig makes by itself when the camera, the tracker or requested
video stops working, when the recordings drive is nearly full, or when tracking
is switched off during a task. The pause saves its cause. It never resumes by
itself: the operator clicks Resume once the problem has cleared. A rat the
tracker simply cannot see (climbing, in a hand) never causes one. If a
behavioural record stops saving, training ends for the session instead. See
ADR-0317.

### Trial epoch (free / in-block / post-block)
How the longitudinal analysis tags each trial by its relationship to an
[intervention block](#intervention-tag): **free** = a normal, counterbalanced
trial (the animal's uncoerced behaviour); **in-block** = a trial inside an active
block, where the schedule is forcing one side; **post-block** = a normal trial
shortly after a block ended (to see carryover). Blocks are kept, not thrown away —
baseline strategy is measured on *free* trials, the animal's response on *in-block*
trials, and persistence on *post-block* trials. A [probe block](#probe-block)
trial is tagged as its own **probe** epoch, kept out of all three reinforced sets.
See ADR-0112, ADR-0115, and ADR-0134.

### Trial number
The number people see for a Phase 3 trial, counted from 1: the trial CSV's
`trial` column, the trial ribbon, the Notes dialog, **Mark moment** and the text
summary all use it. Code and saved notes keep a 0-based `trial_index`, so trial
number = `trial_index` + 1. Not an attempt number: an [interrupted
attempt](#interrupted-attempt) re-runs under the same trial number with a higher
`attempt`. See ADR-0331.

### USB CDC
The USB standard that lets a device pretend to be an old-style serial port, so
`COM3` on the PC is a *virtual* port rather than a wire. The Due has two, and the
difference matters:

- **Native USB** — the SAM3X chip is itself the USB device, servicing its CDC
  endpoints from the firmware's main loop. Data moves at USB speed and the 115200
  baud both sides quote is ignored (nothing is clocked at that rate). A hung loop
  therefore stops the link while the board still looks plugged in. This is the
  port that wedges ~1030 s after the host opens it, which is why we left it.
- **Programming port** (what the rig uses now) — the SAM3X's real UART goes to a
  separate ATmega16U2 chip, which does the USB talking. 115200 is a genuine wire
  rate here, and opening the port resets the board.

See ADR-0062, ADR-0064 and ADR-0065.

### Uncertain write
A command whose network write failed partway, so the host cannot tell whether
the board received it. The rig never resends it (a resend could double the
water) and records it as `uncertain` in the
[delivery ledger](#delivery-ledger). See ADR-0307.

### Upsert (keyed merge)
Update-or-insert: fold a batch of edited rows into an existing table *by a key*
(e.g. `(animal_id, date)` for the daily log, `session_id` for annotations),
replacing the matching row or adding a new one, and leaving every other row
untouched. The records tools upsert rather than overwrite so that a save from the
[Records Manager](#tk--tkinter) GUI can't drop a row someone added straight in
Excel (and vice-versa) — the basis of the reversible CSV<->Excel design. The one
thing an upsert can't carry across surfaces is a *deletion*. See ADR-0085.
The Records Manager's Daily entry goes one step further with a **field-level
merge**: it writes only the fields the operator changed over the row as it is
on disk, and refuses if another editor changed one of the same fields
(ADR-0337).

### Valve (R1–R3) / task valve
Each reward port (left, right, center) has three liquid valves, named R1, R2
and R3 (firmware solenoid indexes 0–2), so a port can hold up to three
liquids. The **task valve** is the one a task rewards from: always R2 today.
The operator declares what each valve holds on the Task tab's **Liquids...**
grid; only the task valve's liquid sizes the reward, and every bundle records
the grid in `config/valve_liquids.json`. See ADR-0306.

### Video segment / video coverage
A **video segment** is one continuous stretch of saved video inside a session,
with its own video file, frame file (sidecar) and start and end times. A
session can have none, one or several; segment 1 is `video/<id>.mp4`, later
ones `video/<id>_v02.mp4` and so on. **Coverage** is which parts of the
session have video. Turning video off on purpose is a coverage choice and the
session continues; losing video the operator asked for is a fault, and the
manifest records which it was (`started_by` / `ended_by`). Positions for the
whole session live in the [tracking file](#tracking-file), not in a video.
See ADR-0314.

### Watchdog
Code whose only job is to notice that something has stopped working and raise the
alarm. The [broker](#broker)'s watchdog uses a
[liveness probe](#liveness-probe) to spot a frozen Arduino within ~25 seconds,
where previously a dead rig looked identical to a quiet one and went unnoticed for
17 minutes. It reports; it cannot revive the board (only the RESET button does
that). See ADR-0062.

### Water target (daily water)
Each rat's daily water need in millilitres (`daily_water_ml` in `animals.json`,
e.g. 8 mL for rat 600). It is the yardstick the Stop-time summary measures a
session against: whatever is not earned (`target − earned`) is the
**supplement** given in the home cage later. It can also size the reward: when
the rat has no explicit `reward_ul` in `animals.json`, the rig sets the volume of
one correct-trial reward under the [session cap](#session-cap-soft-cap) so that a
rat at chance over the full cap earns a set fraction of the day's water (half, by
default) and a perfect rat earns exactly all of it:
`uL per reward = daily_water_ml × 1000 × water_at_chance_fraction ÷ (max_trials × 0.5)`.
An explicit `reward_ul` (70 µL for every rat today) overrides that derived
volume so the reward is the same size across rats. Either way the pulse width is
read backwards off the reward calibration curve. See ADR-0191.

### White noise
A hiss made of random values, with roughly equal energy at every frequency the
speaker can play (so it has no pitch). The rig makes it on the fly, a new random
value each [DAC](#dac) sample from a [PRNG](#pseudo-random-number-generator-prng),
rather than playing a stored recording, so it never repeats. Shaped by
[amplitude modulation](#amplitude-modulation-sam) it is the alternative to a pure
tone as a cue. See ADR-0221.

### Worktree
A second working folder for the same git repository, checked out on a different
branch. The rig uses one so code being changed (`os_code_t_maze_dev`, branch
`handover/implementation`) sits beside the code that runs daily sessions
(`os_code_t_maze`), and neither disturbs the other. Both share one history, so a
finished change reaches the live folder by a merge, not a copy. See "Working in
the dev worktree" in [`AGENTS.md`](../AGENTS.md).
