# Flow calibration

**Calibration Stop** analyzes a rejected attempt before the executor retries.
It can assess executor efficiency and QA quality separately. The node type is
`calibrator`. Some Flows name this node `Optimizer`.

## Set up the route

1. Add **Calibration Stop** to the canvas.
2. Connect `Result.FALSE → Calibration Stop → Task Executor`. The retry
   context follows this route. Remove any direct FALSE edge from the same
   Result to the executor.
3. Choose **Pause after FALSE** in Parameters. Set it to `1` to analyze the
   first rejection. The default threshold is `2`.
4. Use **AutoSkip** to bypass the analysis temporarily. The node forwards the
   retry context immediately without a model call, report or intervention.

After **Retry without edits** or **Apply edits**, the next rejection triggers
analysis again.

## What the engine sends

The engine supplies the current task, the QA verdict, the configurations of
the nodes in `reviewed_nodes` and their actual steps, durations, skills and
generated files. If Work Reviewer is active, it attaches `work-review.md`.

The agent returns a `node_reviews` entry for each node with a score from 0
to 100, an assessment, actions taken, evidence, shorter alternatives, expected
benefits and recommendations. In an Executor + QA setup, automatic changes
are restricted to `Executor.instructions`, `QA.instructions` and `QA.prompt`.
Other recommendations remain advisory.

The run directory contains `runs/<timestamp>/calibration.json` and the
checkpoint.

## Review proposed changes

**Why it failed** shows individual findings and a feedback field labeled
**How should this be fixed?**. Regenerate Prompt treats this feedback as
a user decision.

**Proposed edits** has one section for every node in `reviewed_nodes`. It
shows the score, recommendations and side-by-side differences. **No changes
recommended** indicates that a node has no diff. Clear the checkbox next to
any edit you want to skip. An unknown or obsolete `node_id` cannot receive edits.

## Choose an action

| Action | Effect |
| --- | --- |
| Apply edits | Write the selected changes, reset the task counter and retry |
| Retry without edits | Keep the current files and continue the revision |
| Regenerate Prompt | Launch GrillMe with the report, notes and files |
| Stop Flow | Cancel the run and remove the checkpoint |

**Closing the calibration dialog cancels the run and removes its checkpoint.**
Result confirmation and Retry Attention keep the run paused when you press Esc
or close the window. The main toolbar's Stop command saves resumable progress.
Generated files remain on disk in each case.

## Skills

Codex receives pinned skills as `SkillInput` before its first step. System
skills cannot be edited or deleted.
