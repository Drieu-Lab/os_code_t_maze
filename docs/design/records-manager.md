# Records Manager: picking up where the operator left off

**Living brief · 20 December 2026 · Design owner: Ravi (RJ)**

Interim usability target: Monday 21 December. This is a design handoff,
not operating instructions, implementation approval or evidence of release.
See the [implementation checklist](records-manager-implementation.md),
[shared GUI brief](gui-design.md) and [system design](../system-design.md).
For live work use instructions verified against the running release.

**The test of the design:** after leaving the room for two hours, can the
operator tell which animal and day they are editing, what was already saved,
what the rig estimated and what still needs attention, without relying on memory?

## What we know

RJ's account, 19–20 December. One experienced operator, not yet a usability
test with the incoming experimenter. The newcomer may independently manage
a cohort, including its records and processing. Do not assume they know Git
or will use every feature.

- The scale is beside the PC. Each animal comes from a labeled cage and is
  weighed and entered individually. RJ compares the last real weighing,
  recent water access, distance from the existing welfare threshold and the
  longer trend. A calendar day's total need not cover the interval between
  weighings. The scientist interprets the change.
- RJ usually commits after weights. Training follows, sometimes with more
  than one session. Home-cage supplements are given and entered later. A
  morning commit cannot contain those later edits. Historical rows reveal
  gaps during routine entry; a today-only view lost that capability in review.
- Reports, alignment, checks and offline tracking have often waited until
  analysis. RJ has not routinely used Sessions. A conspicuous place to
  discover pending work matters more now than new analysis features.
- Space pressure has prompted manual copies to `Z:` followed by immediate
  local deletion, without a file comparison. This describes a risk, not a
  recommended procedure. Institutional recovery has not been tested by RJ.

## Boundaries and evidence

**Current dev baseline: `a8fddef`, not a live-version claim.** The Tk app
has five tabs and a crowded toolbar. Selecting another animal starts a fresh
form; opening a saved history row loads it. Saving replaces the whole row for
that animal and date. The Dashboard reads recordings for its day account;
the Daily table reads a generated session list that can lag behind Stop.
These are behavioral risks to test, not problems solved by changing labels.

**RJ's direction:** retain one application, editable history following the
selected animal, an always-visible daily water total, the existing curves,
two-step roster saving for Monday and a dedicated Data management tab.
Use plain language throughout. The wording and safeguards below are proposed
for verification; example values are synthetic. No prototype defines a rule.

- Experiment Control owns session preparation and execution. The operator
  chooses a procedure afresh; neither cohort nor performance advances training.
  Recording preserves what happened. Reporting computes results. Records
  Manager shows evidence and requests edits; displaying a tab changes nothing.
- Preserve the [records contract](../records-schema.md), attribution and
  [profile boundaries](../decisions/0319-experimenter-profiles.md). The profile
  selects recording locations and whose animals appear in daily work. The
  **animal owner**, **session trainer** and **person editing** can differ.
  The lab roster, rig notes and underlying records history are shared.
- Keep existing protections under RA26A102 §14d and the approved reporting
  rules. Preserve the below-80% flag; do not invent a new cutoff, treatment,
  watering recommendation or Start refusal. No growth-model change.

## Proposed workspace and wording

Keep **Experimenter profile: AL** (or **No profile**) and **Editing as: KP**
visible. Show unsaved work, failures, stale reports and active jobs even
outside Data management. Pair each warning with its scope and next safe action.
Never rely on color, hover or a filename. Keep routine controls near their
result; reveal infrequent details without hiding an existing value or edit.

### Daily entry

Keep today's cohort summary above the editor. Put the animal, record date,
**New / Existing / Unsaved** state and a dated **Save daily record** together.
Place the day's read-only water breakdown beside the editable measurements.
Keep **Daily history** underneath, with visible dates, animal IDs and units.
At smaller heights scroll history and details, not the only way to save.

- **Weight (g)**, **Baseline weight (g)**, **% of baseline**, **Change (g)**:
  show the previous measurement's date and value, skipping unweighed days.
  No comparison without a prior measurement. Keep baseline visible; make
  its edit deliberate and preserve historical values. Show current alerts
  in words. Keep **Daily notes** specific to the selected animal and date.
- Under **Home-cage water**, label by purpose, not apparatus. Both volumes
  can come from the same kind of tube. **Task supplement (mL)** is measured
  water given in addition to task rewards (`supp_water_ml`). **Main supply
  (mL)** is measured cage water, usually on a non-task day (`bottle_water_ml`).
  “Count each amount once. Do not re-enter rig rewards here.”
- Keep **Water schedule** (restricted / ad lib) separate from **Water method**
  (task earned / measured tube / timed access). Explain existing defaults and
  prefills; an unset method is not a measurement. Do not infer from weekday,
  volume or session count. A blank saved regime currently means restricted.
- Expand **Timed supplement & ad-lib periods** for minutes of brief access,
  the clock times **Ad-lib access began / ended**, older supplement text and
  **Set schedule or method for a date range** (formerly *Mark span*). Keep
  recorded exceptions visible when collapsed. Minutes are not mL. Brief
  access alone does not change the schedule. Preserve the older text until
  a human reconciles it. Never count an estimate as an amount given.
- Always show **Total water (mL)** for the selected date and a total column
  in history. Distinguish task and operator-triggered manual reward estimates
  across sessions from both recorded home-cage amounts. Use reporting's
  credits and gaps, not a sum of displayed cells. This is not measured intake.
  Show saved values separately from unsaved edits. Show **Estimated remaining
  supplement** for today only when supported, never as an editable prefill.
  A missing target alone does not erase known amounts. Historical review
  must not suggest giving a past shortfall today.
- Choosing an animal focuses its history. **All animals** means all in
  scope; opening a row there keeps that view. **Back to today** restores
  context. Preserve full history and recent gap markers. Distinguish **No
  daily record** from **Weight not recorded**. Respect ad-lib and retired
  exclusions. A missing row is not proof of no water. An optional gaps
  filter must not silently change the dates checked.

**Return visit:** selecting a saved animal/date loads its saved fields.
Changing keys cannot carry one animal's values to another. Offer to keep
editing before discarding a draft. Review historical replacements and
clears with old and new values. A failed save must not look successful.

### Sessions

Keep the session list, filters, selection, offline tracking and metric choices.
Use **Accuracy (%)**, **Manual rewards (mL, est.)** and **This session**
instead of ambiguous abbreviations. **Open recording folder** locates evidence.
Keep **Recorded results and live notes** read-only. **Session review notes**
are separate: activity checkboxes add text, not husbandry edits or proof of
what ran. Reserve space for **Save review notes** and **Review animal ID…**.

Identity review is not a roster rename. Show the recorded ID, other animal,
evidence and effect of dispute, confirmation or clearing. A dispute excludes
the session from both animals' accounts and withholds both remaining
estimates; confirmation credits the corrected animal once. Preserve the
original and decision history. Do not confuse access to the dialog with a
verified correction.

### Animal roster

Show the shared list beside **New animal** or **Edit animal [ID]**. Use
the lab-wide ID from the cage, not an inferred next number. Group **Animal
owner**, cohort, birth date, aliases and status. Explain that an unassigned
or different owner prevents a profiled Start. Keep rename, retirement and
removal distinct; retirement retains identity and history.

Allow cue side and daily target to be decided later. **High tone / fast noise
→ side** is required for named cued procedures; only the base procedure can
use its default. The daily target is for accounting, not reward sizing.
Keep shared cued assignment and legacy reward under **Additional settings**;
show existing values and conflicts. The pilot procedures specify 70 µL, not
a new roster default. The assignment affects shared edits, not today's
selection ([ADR-0332](../decisions/0332-fresh-procedure-choice.md)).

**Add to list / Apply edit to list** changes the pending list only. Show
which animals changed. **Save roster** writes all pending changes; distinguish
unapplied form edits. Do not imply an individual animal was saved earlier.

### Weight & water

Keep the Dashboard curves and controls. Label **Weight (% of baseline)**,
**Start date**, **End date**, **Update chart** and **Show daily water (mL)**
for one selected animal. Status describes the end date. Distinguish calendar
weekends from recorded ad-lib periods. Keep welfare exceptions readable
without inspecting a graph.

### Rig log

Use **New rig note**, **Animals affected**, **Applies from / through**,
**Save rig note** and **Mark as resolved**. Explain that blank animals means
all profiles, blank start means now and blank end means ongoing. A date alone
covers the day. Resolve an issue to keep its history; deletion is separate.

### Data management

Move operations out of the global toolbar, not out of sight. Keep the
individual actions and surface pending work and failures in the header.

- *Fit pending sessions* → **Align video and rig clocks**. Eligible fits
  write timing results and update recording metadata. No video is different
  from a failed fit. Explain unsupported multiple segments; keep all clips.
- *Generate files* → **Update session list & reports**. Rebuild the list
  and workbooks after alignment. **Reload saved records** only rereads files.
  **Import workbook edits** writes records. Preserve overwrite warnings.
- *Integrity check* → **Check for record inconsistencies**. State the scope
  and freshness of the loaded data. Dismissing a finding is not repairing it.
- *Commit records* → **Review & commit records…**. Local Git history may
  include other editors' saved changes. No push or recording copy is implied.
- *Run / Stop DLC* → **Run / Stop offline tracking** (DeepLabCut). Keep
  session selection, progress, cancellation and the rig-use interlock.
  Preserve file access and profile-locked folder controls. Adding a search
  folder does not transfer recordings.

## Message examples for rehearsal

- “812 · 21 Dec · Weight not recorded. A daily record exists. Review daily entry.”
- “812 · 5.50 mL accounted for, plus 7 minutes of access. Volume unknown;
  remaining supplement unavailable.”
- “Roster not saved. Another editor changed it. Note pending edits before
  reloading and reapplying them.”
- “Three newer recordings are not in this list. Update session list & reports.”
- “Records committed on this computer. No push performed. Recordings are
  not included.” If transfer verification is absent, say **Not checked**.

## Later design questions

RJ prefers individual roster saves eventually. Mixed task and timed-access
tags remain unresolved; Cohort 1 supplements were measured. Explore changing
baselines, longitudinal review, electrophysiology and links from marked
observations to analysis without replacing original evidence.

`Z:` is the preferred analysis source for now. Three retained copies in
separate physical locations after local removal are a goal, not an established
property of the drive. Explore profile-specific exports, recovery tests,
version-aware verification after clock fits and interruptible transfers.
Keep copying and local removal separate. No storage migration, automatic
cleanup, Git policy change or one-click processing is approved here.

Update this brief after review with date, observer, decision, reason and
evidence that could change it. Keep execution evidence in the checklist;
keep scientific policy and operating instructions in their governing sources.
