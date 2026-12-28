# Plan to speed up FlowAI and stabilize retry quality

**Date** August 25, 2026
**Status** Implemented on August 25, 2026
**Project** `C:\dev\FlowAI`
**Target Flow** `!_projects/ai-flow-20260821-162833/ai-flow-20260821-162833.flowai.json`

## 1. Purpose

This plan addresses systemic problems that make a simple iteration take tens of minutes. They lead to repeated work, stagnant QA scores, unclear run status and lost task progress after STOP.

Each section describes the problem, cause, proposed change, algorithm, tests and acceptance criteria. Preserve QA quality and existing results. Keep Executor free of a fixed time limit.

## 2. Confirmed symptoms

1. QA scores for Task 2 went from `82 → 86 → 1` despite the last response containing `verdict=true` and an empty `must_fix`. The engine accepted a malformed QA response, creating the appearance of a quality drop.
2. For E21, QA had approved the cutout, shadow, padding, registration and confinement. The retry still optimized the shadow mask while leaving the clean plate defect unresolved.
3. `tools/lock_e21_retry_shadow_mask.py` ran up to 12,000 expensive iterations without early stopping and saved its result only at the end.
4. Executor was active on screen. An earlier diagnosis incorrectly identified Optimizer because a stale checkpoint no longer reflected the current node.
5. Several tasks shared one Executor thread. Its context grew to about 181,000 tokens, making even a simple read take over a minute.
6. Prompt Reviewer reprocessed completed technical specifications and received a lengthy description of the entire Flow.
7. QA reran deterministic checks of SHA values, manifests, status and file structure on every pass. It lacked a verified evidence packet and a hash-based cache.
8. Result TRUE, the engine checkpoint and the project's `progress.json` each record state. An outdated status in one source can block the next task.
9. The old Flow lacks structured `issues/defect_id` fields and a retry guard. Minor wording changes can disguise a recurring defect.
10. STOP can interrupt work after the engine removes the active node from the queue. Clearing the checkpoint then prevents reliable recovery.
11. Dozens of candidates and retries accumulated in a single position directory without a clear `current` pointer. This slowed scans and increased the risk of using stale artifacts.
12. FlowAI infers `_generated_files` from paths in the inputs. Sources, attachments and even `SKILL.md` can appear as generated output.

## 3. Implementation constraints

- Use operation budgets, convergence checks and progress tracking to control Executor. Avoid a fixed timeout.
- Require visual QA.
- Prevent user overrides of technical blockers.
- Preserve old artifacts without overwriting them.
- Keep the task's immutable source files intact.
- Create all new runtime files within the corresponding project directory.
- Keep older Flows loadable without manual migration.
- Explicitly migrate the affected Flow to activate the fixes immediately.

## 4. Target execution cycle

```text
Task contract
    ↓
Executor addresses only failed checks
    ↓
Deterministic QA packet
    ↓
Visual QA
    ↓
Result
    ├─ TRUE  → atomic transition receipt → next task
    └─ FALSE → retry contract
                 ├─ new defect → targeted retry
                 ├─ second occurrence or regression → Pause · Attention
                 └─ system error → Optimizer proposal without file writes
```

**Core rule.** Convert the previous review into a machine-readable contract. Specify exactly which changes are allowed, which checks have passed and which hashes must remain unchanged.

---

# Stage 0. Capture the current state and make it recoverable

## 0.1. Capture an immutable diagnostic snapshot of the affected run

**Problem.** Changes during debugging can obscure evidence or lead to evaluating new behavior against modified files.

**Cause.** Logs, checkpoints and artifacts change between runs. Some state exists only in the latest run log.

**Changes**

- Create `.flowai/runtime/diagnostics/<run-id>/` under the affected project.
- Record paths and SHA-256 values for the current Flow file, run log, checkpoint, task state, `progress.json`, QA responses and current E21 artifacts in a manifest.
- Avoid unnecessary copies of large files. Path, size, modification time and SHA-256 suffice for immutable artifacts.
- Mark the snapshot as read-only in the manifest. Preserve the permissions of user files.

**Implementation.** Add a module such as `flowai/diagnostics.py` and integrate it into the recovery or diagnostics command.

**Tests**

- Verify that the snapshot includes all required references and hashes.
- Recreating a snapshot leaves earlier ones intact.
- Every new file stays within the project workspace.

**Acceptance.** Tests can reproduce run `20260825-104146-478698` unambiguously without relying on current UI state.

## 0.2. Recover an active task from a legacy run log

**Problem.** After STOP, completed or active tasks appear lost although the files remain on disk.

**Cause.** The checkpoint may have been cleared after removing the active node from the queue.

**Changes**

- Add a `Recover progress from last run` action.
- Recover completed tasks from confirmed Result receipts.
- Mark the last unfinished task as `pending` or `paused`. Leave it incomplete.
- Show the user a summary before resuming. Require manual startup.
- Save the recovery checkpoint under `.flowai/runtime/checkpoints/`.

**Algorithm**

1. Find the latest run log for this Flow and project pair.
2. Replay events through the last valid completed node.
3. Verify Result receipts and artifact hashes.
4. Reconstruct task state.
5. Requeue the interrupted node with its last valid inputs.

**Tests.** Recover after STOP at Executor, QA, Result and between tasks. A corrupt log must leave the existing checkpoint intact.

**Acceptance.** The affected project restores Tasks 1 and 2 as complete and Task 3/E21 as unfinished and ready to resume.

---

# Stage 1. Make QA scores reliable

## 1.1. Define a strict response contract for Task Reviewer

**Problem.** The Flow accepts `verdict=true` alongside `score=1` as a success. The resulting score drop makes quality changes hard to interpret.

**Cause.** The old schema allows arbitrary numeric `score` values without specifying a 0–100 scale. The engine essentially checks only the Boolean `verdict`.

**Changes**

- Define `score` as an integer in `0..100`.
- Add `pass_threshold` with a default of 80 and make it configurable on the node.
- Accept `verdict=true` only if all of these conditions hold.
  - `score >= pass_threshold`;
  - No blocking issues remain.
  - `must_fix` is empty.
  - All required checks have passed.
- Require at least one issue or an explicit `system_error` for `verdict=false`.
- Send an invalid response back to the same QA model once for schema correction without repeating file analysis.
- If the correction is still invalid, enter `Pause · Attention` with reason `invalid_qa_contract` and suspend the Flow.

**Response structure.** This example shows the fields. A rejection with no issues and no system error requires correction.

```json
{
  "verdict": false,
  "score": 72,
  "pass_threshold": 80,
  "issues": [],
  "must_fix": [],
  "checks": [],
  "evidence_files": [],
  "system_error": null
}
```

**Implementation.** Update `flowai/models.py`, Task Reviewer execution and validation in `flowai/engine.py` and the Result and Stats interfaces.

**Tests**

- Reject TRUE with score 1.
- Reject TRUE with a blocking issue.
- Reject FALSE without issues or a system error.
- Accept score 80 with all checks passing.
- A second invalid response puts the Flow in Attention.

**Acceptance.** The engine cannot record a successful QA verdict below the threshold.

## 1.2. Separate scores by task and attempt

**Problem.** An older attempt or a different task can appear to represent the current Flow score. The user may expect that number to change while Executor is working.

**Cause.** The UI shows the last known number without identifying the task, attempt or review time.

**Changes**

- Record `task_id`, `attempt_id`, `qa_run_id` and `evaluated_artifact_hash` with each score.
- Show `Last QA score for task E21: 45` in the header and Stats.
- When Executor changes an artifact, show `Awaiting recheck` until QA evaluates the new version.
- Keep separate histories per task, such as `45 → pending → 68`.
- Avoid treating scores from different tasks as successive attempts at one result.

**Tests.** A score of 100 on Task 1 stays out of Task 2's chart. A new hash marks the previous score as stale.

**Acceptance.** The UI identifies the task, attempt and hash associated with each score.

## 1.3. Add structured QA issues with a stable `defect_id`

**Problem.** Rephrasing a defect can make it appear new, allowing a third, fourth or later automatic attempt.

**Cause.** The legacy Flow mainly returns `reason/must_fix`. The fallback ID uses the entire text.

**Changes.** Each issue contains the following fields.

```json
{
  "defect_id": "clean_plate.patch_seam.E21.lower_right",
  "category": "clean_plate",
  "severity": "blocker",
  "rule_id": "seam_visibility",
  "description": "Visible patch boundary",
  "target_files": [".../ai_clean_plate_registered.png"],
  "target_regions": [{"x": 420, "y": 310, "w": 180, "h": 140}],
  "fix_action": "Reconstruct paving continuation without touching accepted cutout/shadow",
  "evidence_files": [".../qa/crop-seam.png"]
}
```

- Compute `defect_id` from the normalized category, rule ID and logical element or region. Exclude free-form text.
- Allow descriptions to change without affecting defect identity.
- Normalize legacy reviewer schemas for compatibility.

**Tests.** Two descriptions of one seam yield the same ID. A seam and a ghost fragment get different IDs.

**Acceptance.** A defect recurring on the next check is detected regardless of QA wording.

---

# Stage 2. Fix only what failed review

## 2.1. Create `retry_contract.json`

**Problem.** Executor spends time on an approved shadow while leaving the actual clean plate defect unchanged.

**Cause.** Written QA recommendations combine background information, passed checks and required fixes. The agent chooses which part to optimize.

**Changes.** After each FALSE, the engine writes a contract in the current attempt directory.

```json
{
  "task_id": "E21",
  "source_qa_run_id": "...",
  "failed_checks": ["clean_plate.patch_seam", "clean_plate.paving_continuity"],
  "protected_passed_checks": ["cutout", "shadow", "padding", "registration", "confinement"],
  "editable_files": ["ai_clean_plate_registered.png"],
  "editable_regions": [],
  "immutable_files": ["extracted_rgba.png", "shadow_rgba.png"],
  "immutable_hashes": {},
  "required_outputs": [],
  "acceptance_checks": []
}
```

- Make this contract the primary retry assignment for Executor.
- Include hashes for protected files that passed. Flag changes to those hashes as regressions before QA.
- If a repair genuinely requires modifying a protected component, require explicit approval from QA or the user and an explanation of the dependency.

**Implementation.** Add a `RetryContract` model, generate it after Task Reviewer and pass it to Executor.

**Tests.** An E21 retry may modify the clean plate while protecting the cutout and shadow. Approved hashes remain unchanged.

**Acceptance.** E21 retries skip shadow-mask fitting and touch only files and regions related to the failed clean plate.

## 2.2. Verify the objective before running a tool

**Problem.** Even with a correct prompt, the agent can write an expensive script whose objective is unrelated to the reported defect.

**Cause.** No automated check links the command or output file to `failed_checks`.

**Changes**

- Before running a local script, Executor registers a short `operation_intent` specifying the target check, input files, output files, metric and maximum operation count.
- The engine rejects the intent when an output is immutable or protected, or when the target check has already passed.
- Require progress reports and a checkpoint of the best candidate for long-running optimization scripts.
- Explain the specific contract violation to the agent without charging a rejected intent as a full attempt.

**Tests.** Reject a shadow operation when only clean_plate failed. Accept an operation that patches the clean plate.

**Acceptance.** Every expensive operation must target an active failed check.

## 2.3. Detect regressions before repeating QA

**Problem.** Executor may degrade an approved component. QA then spends an entire cycle rediscovering an obvious regression.

**Cause.** Hashes of approved artifacts go unchecked between attempts.

**Changes.** After Executor finishes, compare `immutable_hashes` and the deterministic checks against the retry contract. Handle any discrepancy as follows.

- Skip the expensive visual review.
- Save the attempted files.
- Record `regression_detected`.
- On the first occurrence, send Executor the exact diff.
- On recurrence, enter `Pause · Attention`.

**Tests.** Detect a one-byte change in an approved shadow and allow authorized clean plate edits.

**Acceptance.** A damaged protected artifact is caught before another full QA pass.

---

# Stage 3. Control long computations without a wall-clock timeout

## 3.1. Introduce an operation budget and convergence policy

**Problem.** A simple task takes 30–40 minutes because the script runs 12,000 expensive iterations with no early stopping.

**Cause.** A large fixed iteration count keeps the loop running after progress stalls or the target is met.

**Changes**

- Avoid a time limit in minutes.
- Require the following parameters for iterative work.
  - `max_iterations` or `max_evaluations`
  - `target_metric`;
  - `acceptable_threshold`;
  - `no_improvement_patience`;
  - `min_delta`;
  - `checkpoint_every`;
  - `cancel_token`.
- Finish as soon as the result reaches the threshold.
- When meaningful improvement stops, end the current algorithm and return the best candidate.
- If that candidate fails acceptance checks, enter Attention and offer a change of method. Avoid repeating the same exhaustive search automatically.

**Tests.** A simulated optimizer stops on a plateau after the patience interval. Reaching the target ends the loop early. Cancellation preserves the best candidate.

**Acceptance.** Every long optimization reports progress and saves checkpoints. Thousands of unproductive iterations cannot run silently.

## 3.2. Save the best candidate during execution

**Problem.** Pressing STOP after 30 minutes loses the best in-memory result when the script writes only at the end.

**Cause.** The script defers saving until its last line.

**Changes**

- Every N iterations, atomically update `best/current.json` and save a new versioned candidate.
- Record the metric, iteration, input hashes and algorithm version.
- Preserve accepted outputs.
- On cancellation, end the child process and write `interrupted_operation.json` referencing the latest best candidate.

**Tests.** Cancelling mid-loop leaves a valid PNG and manifest. A partially written file never becomes current.

**Acceptance.** After STOP, users can resume from the last valid candidate.

## 3.3. Show progress for the active operation

**Problem.** The UI only says `Executor running`. Users cannot tell which script is active, why it takes so long or whether it is making progress.

**Cause.** The child process sends no structured progress events.

**Changes.** Display the node, task, operation, iteration or evaluation count, best metric, last improvement, elapsed time and STOP button. Show `Pause · Attention` when the `no improvement` limit is exceeded.

**Tests.** The UI receives monotonic progress updates. A stale checkpoint cannot replace the live active-node state.

**Acceptance.** Within 10–20 seconds, the user can see what Executor is doing and whether the result is improving.

---

# Stage 4. Keep task progress in sync

## 4.1. Make the Result receipt authoritative for transitions

**Problem.** Even after Result returns TRUE, the next Executor reads a stale `progress.json` and treats the previous step as incomplete.

**Cause.** The engine checkpoint, Result and project metadata update independently without an atomic commit.

**Changes.** Create a `TaskTransitionReceipt` after a successful Result.

```json
{
  "receipt_id": "...",
  "flow_id": "...",
  "project_id": "...",
  "task_id": "step-02",
  "result_node_id": "...",
  "verdict": true,
  "approved_artifact_hash": "...",
  "accepted_at": "...",
  "next_task_id": "step-03",
  "state_patch_hash": "..."
}
```

- Write the receipt atomically under `.flowai/runtime/receipts/`.
- Advance the queue, update the task status and commit the checkpoint in one transaction.
- Use a deterministic project transition adapter to update the project's `progress.json`.
- If the adapter fails, retain TRUE, keep the task in place and display a technical error.

**Tests.** Simulate a crash at each transaction step. Reapplying the receipt is idempotent. The next task sees the previous task as complete.

**Acceptance.** Once TRUE is committed, every node sees the previous task as complete.

## 4.2. Keep progress status under engine control

**Problem.** When QA or Executor edits `progress.json` directly, recorded status can silently diverge from engine state.

**Cause.** Project prompts compensated for missing transition logic in the engine.

**Changes**

- QA returns a verdict and evidence.
- Executor creates task artifacts.
- Result confirms the transition.
- The engine or adapter updates status.
- Remove manual update requirements for `order_status`, `progress` and `cut_order` from node instructions.
- Prevent agent nodes from writing status metadata files.

**Tests.** Block attempts by QA or Executor to write a state file. Allow the adapter to update it after a receipt.

**Acceptance.** Each class of data has one owner. Read-only QA has no bookkeeping duties.

## 4.3. Reconcile state when opening a Flow

**Problem.** After an unexpected shutdown, the checkpoint and project manifest may disagree about the latest state.

**Cause.** Older versions lacked atomic transactions.

**Changes.** Compare receipts, checkpoints and project state at startup. Give valid receipts precedence. Apply only safe, idempotent patches automatically. Show a preview and enter Attention if anything is ambiguous.

**Tests.** Cover an old status with a new receipt, a receipt without its artifact and a mismatched artifact hash.

**Acceptance.** Confirmed progress survives closing or restarting the app between Result and the next task.

---

# Stage 5. Enforce `read-only` access

## 5.1. Require `deny_all` for read-only agents

**Problem.** A node with `read-only` access could previously receive automatic approval to create or change a file.

**Cause.** Sandbox and approval modes are separate. A prompt saying `Do not modify files` is insufficient.

**Changes.** Preserve the `read-only → ApprovalMode.deny_all` mapping and add regression tests. Map writable modes separately and explicitly.

**Tests.** Deny direct shell writes, patches, redirection and scripts that write files in read-only mode.

**Acceptance.** A read-only node cannot authorize writes through any standard SDK path.

## 5.2. Audit changes after a run

**Problem.** An external tool, MCP or an unexpected side effect can modify files outside the sandbox's checks.

**Cause.** SDK controls alone do not cover every provider of tools.

**Changes**

- Before running a read-only node, capture paths, sizes and modification times. Hash changed or suspicious files.
- Compare the workspace after execution.
- Ignore access timestamps caused by normal reads.
- On mutation, flag a policy violation, save the diff and enter Attention.
- Show the changed files and offer restoration from a versioned backup. Leave changes in place pending the user's decision.

**Tests.** Detect indirect writes through a helper or MCP without false positives from ordinary reads.

**Acceptance.** Unexpected changes remain visible even if the main sandbox misses them.

## 5.3. Separate Optimizer proposals from applying edits

**Problem.** Optimizer can appear to edit working artifacts or node instructions on its own.

**Cause.** The UI and contract blur the distinction between a structured recommendation and a write to disk.

**Changes.** Optimizer returns only a typed diff or proposal. FlowAI applies permitted configuration changes when the user clicks `Apply changes`. Optimizer never edits task artifacts.

**Tests.** Proposals leave Flow JSON unchanged. Applying creates a backup and audit entry. Rejection has no side effects.

**Acceptance.** Users can identify which recommendations were applied.

---

# Stage 6. Limit context to each task

## 6.1. Add a `task_thread` memory mode

**Problem.** Executor can accumulate 150,000–180,000 tokens from previous tasks, slowing simple operations and mixing old requirements into the current task.

**Cause.** `memory: thread` is keyed only by node_id and reused for the whole Flow.

**Changes**

- Use `{flow_run_id}:{node_id}:{task_id}` as the new thread key.
- Reuse the same thread on retries of the same task.
- Start a fresh thread for the next task with a brief handoff containing its contract, accepted receipts and relevant project profile.
- Save thread IDs and the handoff in the checkpoint.
- Preserve compatibility with `thread` mode.

**Tests.** Separate task histories, retain context on retry and reopen the correct task thread after a restart.

**Acceptance.** Executor context no longer grows linearly with the number of completed tasks.

## 6.2. Compact context using structured data

**Problem.** Even a single complex task can accumulate large amounts of repeated logs and file descriptions.

**Cause.** The thread receives full QA reports, manifests and file lists multiple times.

**Changes**

- Introduce a configurable soft context threshold, for example 80,000 tokens.
- At the threshold, summarize the structured state while preserving relevant messages.
- Always retain current user corrections, the task and retry contracts, receipts and file hashes.
- Send a path and a relevant excerpt for large logs.

**Tests.** Compaction preserves the priority of user corrections and excludes irrelevant data from earlier tasks.

**Acceptance.** A typical retry receives a compact context without rereading the entire Flow history.

---

# Stage 7. Avoid redundant Prompt Reviewer runs

## 7.1. Cache the prepared prompt by task contract hash

**Problem.** Prompt Reviewer takes 1–2.5 minutes before each attempt, even for an unchanged and precise task.

**Cause.** Graph position triggers a review regardless of whether task requirements changed.

**Changes**

- Hash the normalized task contract, user corrections and relevant profile version.
- Store the improved prompt in `.flowai/runtime/prompt-cache/`.
- On retries, reuse the cache and append only the retry contract.
- Skip Reviewer entirely for `contract_ready=true`.
- Invalidate the cache only when requirements, references, the profile or user corrections change.

**Tests.** An unchanged retry skips the Reviewer model. A change to a user note invalidates the cache.

**Acceptance.** Automatic retries avoid spending minutes rephrasing an unchanged prompt.

## 7.2. Remove full Flow descriptions from prompt review context

**Problem.** Reviewer receives tens of thousands of unnecessary tokens and can confuse node rules with the task itself.

**Cause.** The context contains a verbose dump of the entire chain.

**Changes.** Send a capabilities summary, task contract, relevant skill references and output schema. Keep the full Flow JSON available as a diagnostic file outside the default prompt.

**Tests.** The reviewed prompt includes every task requirement without duplicating other nodes' instructions.

**Acceptance.** Reviewer input is substantially shorter and retains every required detail.

---

# Stage 8. Separate deterministic and visual QA

## 8.1. Create a deterministic QA packet

**Problem.** The QA model spends minutes and tens of thousands of tokens checking SHA values, manifests, dimensions, file existence and status. Local code performs these checks faster and more reliably.

**Cause.** A single QA stage writes and runs helper scripts, repeatedly scanning the whole directory.

**Changes.** Before visual QA, build `qa_packet.json` with the following information.

- file existence, size, dimensions, mode/profile;
- hashes and provenance
- manifest consistency;
- required filenames/states;
- protected artifact comparisons;
- validator outputs;
- current-only evidence paths;
- targeted crops of failed regions

The QA model evaluates visual and semantic issues and reuses the automated checks.

**Tests.** Rebuilding the packet is deterministic. A missing file blocks the model call. Read-only QA creates no helper scripts.

**Acceptance.** Local metadata checks finish in seconds and the model concentrates on visual inspection and judgment.

## 8.2. Cache passing checks by input hashes and validator version

**Problem.** Every retry checks the same unchanged shadow, cutout or manifest from scratch.

**Cause.** QA lacks a cache keyed by the specific inputs.

**Changes.** Combine check ID, input hashes, validator version and relevant contract hash in the cache key. Reuse visual checks only if all pixels, evidence and the acceptance rule are unchanged. Any input change invalidates that check.

**Tests.** Reuse PASS for an unchanged shadow. A new hash forces a recheck. A validator update invalidates the cache.

**Acceptance.** Retrying a clean plate skips technical and visual checks of previously accepted components that have not changed.

## 8.3. Require a complete final review before issuing a trusted receipt

**Problem.** Aggressive caching can miss integration errors in the final composite.

**Cause.** Correct components can still produce an incorrect composite.

**Changes.** Before final TRUE, check the current composite or after-map, the required overview and compliance with the acceptance contract. Always perform this integration check, even with cached component results.

**Tests.** A bad composite of an approved cutout and an approved clean plate yields FALSE.

**Acceptance.** Faster QA retains full visual inspection of the final result.

---

# Stage 9. Stop on the second occurrence of a defect

## 9.1. Enable the retry guard in the current Flow and support safe schema upgrades

**Problem.** The user sees the same defect for the fourth time despite expecting Attention on the second occurrence.

**Cause.** The actual legacy Flow file lacks the required retry guard fields and structured issues.

**Changes**

- Migrate `ai-flow-20260821-162833.flowai.json` with these settings.
  - `retry_guard_enabled: true`;
  - `same_defect_threshold: 2`;
  - `regression_threshold: 1` or 2, depending on severity
  - structured reviewer output schema;
  - confirmation/attention routing.
- Add backward-compatible defaults in memory when loading an old Flow.
- Preserve user instructions during automatic upgrades.

**Tests.** Load a legacy Flow. Verify the current Flow has an explicit guard and that two occurrences of the same normalized defect trigger Attention before a third automatic retry.

**Acceptance.** A third attempt at the same defect requires user input.

## 9.2. Correct the Optimizer threshold

**Problem.** Optimizer runs after the first ordinary FALSE, adding narrow prompt patches and growing the context before Executor can handle the specific fix.

**Cause.** The current configuration uses `false_threshold: 1`.

**Changes**

- First FALSE for a clear artifact defect → targeted retry.
- Second occurrence of the same defect or a regression → Attention.
- Run Optimizer for systemic failures in prompt strategy, schema, routing or the engine contract.
- Optimizer classifies the root cause as `artifact | agent_strategy | engine_state | tool_failure`.
- Address engine and state bugs directly. Avoid adding permanent workarounds to Executor instructions.

**Tests.** A first seam defect skips Optimizer. A repeated seam triggers Attention. Invalid routing produces an Optimizer proposal.

**Acceptance.** Routine image corrections leave Optimizer idle and keep prompts stable.

---

# Stage 10. Organize artifacts and select the current candidate

## 10.1. Version every attempt

**Problem.** Dozens of raw, retry and candidate files share one directory. QA scans slowly and may choose an outdated file.

**Cause.** There is no clear boundary between attempts or single pointer to the current one.

**Target structure**

```text
position_01_E21/
  accepted/
  attempts/
    attempt-001/
      artifacts/
      qa/
      retry_contract.json
      manifest.json
    attempt-002/
  current.json
  task_manifest.json
```

**Changes.** Give every attempt an immutable manifest. Record the attempt ID and canonical file hashes in `current.json`. Preserve accepted files and mark older attempts as archived without deleting them.

**Tests.** QA reads only current and protected accepted files. A stale file cannot become current without a manifest update.

**Acceptance.** Every task clearly identifies its current files and already accepted files.

## 10.2. Migrate the existing E21 directory using evidence

**Problem.** Sorting the 119 legacy files by name alone can misidentify approved and current outputs.

**Cause.** Legacy filenames follow inconsistent conventions.

**Changes.** Build a migration manifest from run events, modification times, recorded paths and hashes. Keep ambiguous files in `legacy/` and request confirmation before making them current.

**Tests.** Provide a dry run. Rerunning migration is idempotent and preserves every old file.

**Acceptance.** E21 has a clearly identified current attempt and historical candidates remain accessible.

---

# Stage 11. Identify generated files correctly

## 11.1. Replace `_existing_input_files` with a file change log

**Problem.** The UI and downstream nodes receive sources, attachments and skills as `_generated_files`. They analyze irrelevant files and can choose the wrong result.

**Cause.** The engine recursively scans inputs and counts every existing path as generated output.

**Changes**

- Snapshot the workspace before each writable node.
- After the node finishes, classify files as follows.
  - `attached_files`;
  - `read_files`;
  - `generated_files`;
  - `modified_files`;
  - `deleted_files`.
- Limit generated and modified files to the project workspace. Record the originating node_id and attempt_id.
- Read-only nodes have no generated or modified files.
- Give explicit agent artifact events precedence over paths extracted from response text.

**Tests.** Exclude `SKILL.md` and the source PNG from generated files. Include a new output PNG. Classify a modified manifest separately.

**Acceptance.** Result and QA see only artifacts created or modified by the current node.

---

# Stage 12. Make STOP resumable and discard progress separately

## 12.1. Support resuming after STOP

**Problem.** Stopping a long operation can lose task progress and prevent resumption after a restart.

**Cause.** Cancellation and discarding a run share logic. The engine sometimes saves a checkpoint without requeuing the active node.

**Changes**

- Keep STOP enabled at all times.
- STOP:
  1. Cancel the active command.
  2. Allow a bounded graceful shutdown period for the worker process only.
  3. Save the best candidate.
  4. Requeue the active node and its inputs.
  5. Save a checkpoint with state `stopped_resumable`.
- Provide a separate `Discard run progress` action. Ask for confirmation before clearing the checkpoint and preserve project artifacts.
- Use the same resumable stop sequence when the application closes during a run.

**Tests.** Press STOP during a Python child process, model call and Result Attention. Restarting restores the active node. Discard preserves artifacts.

**Acceptance.** After STOP and reopening the Flow, the user can resume the same task.

## 12.2. Save a checkpoint at each state transition

**Problem.** Diagnostics and the UI can show an outdated active node, for example Optimizer when Executor is running.

**Cause.** Checkpoints miss some changes to the active node, queue or operation.

**Changes.** Checkpoint node starts and finishes, queue changes, Result drafts, GrillMe results, Pause, Attention and STOP. Include `checkpoint_version`, `saved_at`, `active_node_id`, `active_operation_id` and `event_cursor`.

**Tests.** Simulate a crash after node startup. Ensure the UI distinguishes live state from a stale checkpoint and diagnostics use the event timeline.

**Acceptance.** The active node matches in the UI, run log and checkpoint, or the UI clearly marks the checkpoint as stale.

---

# Stage 13. Make diagnostic information easier to use

## 13.1. Show why an operation is running and what needs to change

**Problem.** While Executor is busy, the user cannot see what QA rejected, which checks passed or what the current attempt aims to fix.

**Cause.** The UI omits the retry contract and operation intent.

**Changes.** Show these details in the active task panel.

- QA score and status for the current artifact hash
- failed checks;
- protected PASS checks;
- files currently open for editing
- active operation and progress
- latest meaningful improvement
- reason for Pause or Attention

**Tests.** For E21, show the specific objective `Fix clean plate seam/paving continuity` in the UI.

**Acceptance.** Users can tell whether the Flow is doing the right work without consulting the console.

## 13.2. Explain score changes

**Problem.** A score changes without showing whether the cause was a different check, a task switch or a QA error.

**Cause.** Scores lack a comparison with the previous result.

**Changes.** After QA, show a `score delta explanation` listing resolved issues, new issues, regressions and unchanged blockers. For the first review of a new task, display `First score for this task` and omit the comparison with the previous task.

**Tests.** Switching tasks does not display `-55`. A retry of the same artifact shows exactly which issues changed.

**Acceptance.** Every score change has a verifiable explanation.

---

# Stage 14. Migrate the affected Flow

## 14.1. Update Task Reviewer nodes

**Problem.** Engine changes have little effect on an existing Flow that still requests the old `{verdict, score, candidate_path, reason, must_fix}` schema.

**Changes.** Add structured issues, checks and evidence, a pass threshold, retry contract generation and stable defect identities to the actual QA nodes. Preserve clear user instructions and task-specific acceptance rules.

**Acceptance.** The current Flow returns the new, valid QA contract without manual editing.

## 14.2. Update Executor and Result routing

**Problem.** Executor may miss a targeted retry and Result TRUE may fail to issue a trusted transition receipt.

**Changes.** Executor reads `retry_contract` and Result issues the receipt. Route the first FALSE directly to Executor for a targeted retry. Route repeated defects and regressions to Attention.

**Acceptance.** E21 completes the route without manual `progress.json` edits or repeated shadow analysis.

## 14.3. Update the Optimizer policy

**Problem.** Narrow permanent instructions accumulate for individual tasks without addressing the systemic cause affecting the next task.

**Changes.** Give Optimizer concise evidence for the current task and a list of root cause categories. Have it return a proposal. When only the last attempt matters, omit the rest of the potentially large `work-review.md`.

**Acceptance.** For a state bug, Optimizer proposes an engine or configuration fix that removes the need for future Executors to repair status manually.

---

# Stage 15. Implementation order

1. **Baseline and recovery** — Sections 0.1–0.2.
   Protect existing progress and capture a regression fixture before making changes.
2. **QA contract and stable defect IDs** — Sections 1.1–1.3.
   Prevent misleading scores and endless repetitions of the same defect.
3. **Retry contract and protected passing checks** — Sections 2.1–2.3.
   Focus work on the actual blocker.
4. **Engine-owned transitions and read-only enforcement** — Sections 4.1–5.3.
   Eliminate stale progress and keep nodes within their roles.
5. **Cancelable convergence loop** — 3.1–3.3.
   Stop uncontrolled 30–40 minute loops using convergence checks while retaining flexible run times.
6. **Task-scoped memory and prompt cache** — Sections 6.1–7.2.
   Reduce model latency and prevent task contexts from mixing.
7. **Deterministic QA and caching** — Sections 8.1–8.3.
   Avoid paying for repeated automated checks in model-based QA.
8. **Attempts, file change tracking and resumable STOP** — Sections 10.1–12.2.
   Organize files, identify the right results and preserve progress.
9. **User experience and Flow migration** — Sections 13.1–14.3.
   Expose the fixes to users and activate them in the affected Flow.

Finish each stage with targeted tests. Enable critical correctness fixes as soon as they are verified.

## 16. Required regression tests

1. `qa_true_score_1_is_rejected` rejects invalid scores.
2. `qa_score_is_scoped_to_task_and_hash` keeps scores for different tasks separate.
3. `same_defect_different_wording_pauses_after_second` stops repeated attempts.
4. `e21_retry_changes_clean_plate_only` prevents further work on an approved shadow.
5. `protected_hash_regression_blocks_visual_qa` catches obvious regressions before expensive review.
6. `optimizer_loop_early_stops_and_saves_best` prevents 12,000 unproductive iterations.
7. `result_true_atomically_advances_project_state` prevents a stale `progress.json`.
8. `read_only_node_cannot_write_via_sdk_script_or_mcp` enforces QA and Optimizer permissions.
9. `task_thread_does_not_leak_previous_task_context` prevents unbounded context growth.
10. `prompt_reviewer_cache_reused_on_retry` skips redundant prompt rewrites.
11. `unchanged_qa_checks_are_cached_by_hash` avoids repeating metadata checks.
12. `source_and_skill_paths_are_not_generated_files` verifies the results list.
13. `stop_requeues_active_node_and_restores_tasks` protects progress.
14. `checkpoint_active_node_matches_event_timeline` prevents confusing Optimizer with Executor.
15. `legacy_flow_loads_with_safe_defaults` protects backward compatibility.
16. `current_problem_flow_migrates_with_retry_guard` covers migration of an existing Flow.

## 17. Overall acceptance criteria

- QA cannot pass a task with `score < pass_threshold` or blocking issues.
- The UI never presents another task's score as a drop in the current score.
- Changing an artifact hash marks its previous score as stale or pending.
- E21 retries address the clean plate and preserve the accepted cutout and shadow hashes.
- A second occurrence of a `defect_id` places the Flow in `Pause · Attention` before any third automatic attempt.
- Executor has no wall-clock timeout. Every iterative operation has a budget, convergence criteria, progress reporting and a checkpoint of the best candidate.
- Result TRUE atomically updates task state. An outdated `progress.json` cannot block the next Executor.
- QA and other read-only nodes cannot edit files through the SDK, shell, helpers or MCP. The audit flags unexpected changes.
- Executor memory is isolated by task. A retry retains the required context and excludes other tasks' histories.
- An unchanged task contract skips the Prompt Reviewer call.
- QA reuses unchanged passing checks by hash and performs the final integrated visual inspection.
- Result shows only generated or modified artifacts, excluding sources, references and skills.
- STOP stays available, interrupts the active process and saves the best candidate and a resumable checkpoint.
- Restarting restores completed tasks and the current task.
- The UI follows the live event timeline and clearly marks stale checkpoints.
- All runtime data, manifests, caches, attempts, receipts and diagnostics remain in the project workspace.
- Legacy Flows retain their configuration on open. The affected Flow is migrated and passes the regression suite.

## 18. Expected effect

The speedup comes from removing redundant work while preserving model quality and flexible execution times.

- Executor skips previously approved components.
- The convergence policy ends unproductive local algorithms.
- Prompt Reviewer skips unchanged tasks.
- QA reuses unchanged checks.
- Each task starts with its own context.
- Progress survives STOP, closing and reopening.
- The user sees a reliable score only after QA completes.

Measure success by the absence of repeated work on unchanged checks and steady improvement in the exact artifact QA identified as defective.

## 19. Implementation report

The plan was implemented in the engine, UI and target Flow. The main changes are summarized below.

- The strict QA contract, scores scoped to task and hash, stable `defect_id`,
  retry contract, protected hashes and regression checks are implemented in `flowai/quality_control.py`
  and `flowai/engine.py`.
- Iterative Python commands in a targeted retry require a valid
  `operation_intent`. The UI receives live `iteration/max/best` progress.
- The E21 script replaced 12,000 unconditional iterations with an operation budget,
  early stopping, patience, atomic interim saves and a versioned `current.json`.
- The Result receipt applies a declarative state patch atomically. Reconciliation
  can replay it idempotently. Neither QA nor Optimizer owns progress.
- Read-only mode uses `deny_all` and an audit for mutations after each run. Only
  engine-owned runtime and checkpoint files are excluded.
- Added task-specific threads, content-addressed prompt and QA caches, a deterministic QA packet,
  file change tracking, versioned attempts, resumable STOP and a separate Discard action.
- Save checkpoints atomically using a unique temporary file at every state transition.
  Added recovery from the event log in the UI and diagnostic snapshots.
- Older Flows receive a compatibility schema without mandatory strict mode.
  The target Flow was migrated explicitly.

Run `20260825-104146-478698` was recovered with the first two tasks completed.
The active Task 3/E21 and Executor were requeued. The following files were saved.

```text
!_projects/ai-flow-20260821-162833/
  runs/20260825-104146-478698/flowai-checkpoint.json
  .flowai/runtime/checkpoints/recovered-20260825-104146-478698.json
  .flowai/runtime/diagnostics/20260825-153631-692413/manifest.json
  .flowai/runtime/attempts/c7954580af88446a914de90dc8e7c15b/legacy-index.json
  artifacts/sequential_extraction_all/position_01_E21/attempts/legacy-index.json
```

The legacy index covers 119 E21 files (6 current, 5 protected snapshots and
63 legacy candidates). All previous files remain in their original locations.

The regression suite includes the tests from section 16 and recovery of
the same Executor node after earlier successful executions. All tests and
Ruff checks passed at the time of completion.
