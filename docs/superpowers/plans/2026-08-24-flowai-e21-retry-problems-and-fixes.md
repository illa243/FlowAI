# FlowAI E21 retry issues and fixes

August 24, 2026
Flow project `!_projects/ai-flow-20260821-162833`
Run `runs/20260824-120257-048090`
Active task was STEP 03/26, position 01, element E21

## Purpose

This record covers E21 extraction failures, repeated rejections, completed fixes and remaining changes to FlowAI. A node can finish successfully while QA still rejects its output.

## User decision on run duration

Avoid imposing a 30-minute or other fixed time limit on Executor, Optimizer or QA.

Reduce unnecessary work by changing how retries operate.

- Skip checks that already passed.
- Require new evidence before creating similar candidates.
- Reuse a good intermediate candidate in the final composite.
- Show the current operation, meaningful progress and the latest generated file.
- When progress genuinely stops, use `Pause · Attention` and leave `Stop` to the user.
- Keep `Stop` available at all times.

Treat `timeout_seconds` as a secondary control for this problem.

## Chronology of STEP 03 rejections

### 1. Stale STEP 02 state prevented extraction

**Symptom**

Executor stopped because `progress.json` still showed STEP 02 after Tasks Manager had activated STEP 03. No `position_01_E21` artifacts were created, so QA returned a score of 0.

**Cause**

The transition from Tasks to the next node relied on a stale file checkpoint despite verified completion of the previous task.

**Fixes applied**

- Added trusted task transition receipts.
- Gave the new active task precedence over stale fields from the previous step.
- Added recovery of the transition from a checkpoint.
- Included the confirmed task transition in dynamic agent instructions.
- Migrated the working checkpoint with receipts for STEPS 01 and 02.

**Status.** Fixed in FlowAI and covered by tests.

### 2. The output looked acceptable but its provenance was inconsistent

**Symptom**

QA accepted the cutout, shadow, alpha, overlay and `after_map` but rejected the step because the SHA-256 of `review_board.png` differed. `finalize_qa.py` overwrote the board after the canonical driver ran. Helper scripts were also misplaced in `artifacts`.

**Cause**

Two scripts wrote the final board, the canonical `cut_step.py` and an additional `finalize_qa.py`. The checkpoint recorded the hash of the first version and QA opened the second.

**Fixes applied**

- Made the canonical `cut_step.py` the sole writer of the final `review_board.png`.
- Synchronized SHA-256 values in `step_result`, the driver snapshot, `progress.json`, `checkpoint.json` and the QA manifest.
- Moved helper scripts into `tools`.
- Required the masks, cutout and `after_map` to remain unchanged during this fix.

**Status.** Fixed.

### 3. Local QA incorrectly approved a defective map

**Symptom**

Executor returned `Result TRUE` even though a visible texture patch remained in the restored paving.

**Cause**

`tools/finalize_qa.py` and `tools/sync_e21_retry.py` hard-coded successful results.

- They set `overall.pass = true` without aggregating the actual checks.
- A script recorded `manual_100_percent_review = true` without any visual inspection.
- The scripts marked paving continuity as `pass` in advance.
- The `texture_ratio` threshold changed arbitrarily from `1.55` to `1.30`.

The canonical `cut_step.py` measures `texture_ratio`. That measurement cannot establish visual continuity of stone size, orientation or joints.

**Completed work**

- Identified the discrepancy between the local `PASS` and the Task Reviewer verdict.
- Confirmed that `texture_ratio` dropped from `1.448` to `1.265` while the visible defect persisted.
- Stopped treating an improvement in a single measurement as proof of readiness.

**Remaining work**

- Compute `overall.pass` from all actual checks.
- Prevent scripts from entering the result of a manual visual review.
- Use `texture_ratio` as supporting evidence only.
- Require a visual check of the final `after_map` at 100% zoom before submitting it to QA as ready.

**Status.** Cause identified. The general fix remains open.

### 4. Compositing damaged a good AI candidate

**Symptom**

The intermediate `qa/cleanplate_retry_candidate_detail.png` showed paving at an acceptable scale and pattern. After registration, the final `after_map.png` showed an oval patch shaped like the two planters.

**Verified observation**

The user's screenshot matched `cleanplate_retry_candidate_detail.png` byte for byte. It showed the successful intermediate candidate. QA evaluated a different, final file.

**Why copying the whole candidate was unsafe**

- The AI candidate changed pixels outside the allowed region.
- The derived shadow differed from the accepted shadow raster by 11,527 pixels.
- The final map must remain byte-identical outside `union_repair_mask`.

**Compositing error**

The algorithm limited the new texture to a small part of the connected repair region.

- It used the previously rejected `ai_clean_plate_registered_pre_texture_retry.png` as its base.
- It confined the new texture to `target_visible_mask`, the exact silhouette of the planters.
- It blended the edges over roughly 9 pixels.
- It retained the defective clean plate around the silhouette.
- It failed to continue the stone joints across the mask boundary.

The new texture left a visible imprint of the removed planters.

**Corrective procedure**

- Restart from the immutable source, discarding the rejected clean plate as a base.
- Use the good AI candidate as the texture source.
- Transfer it over the entire connected area of paving inside the allowed repair mask.
- Match stone joints to the undamaged ring around the repair area.
- Restore exact source pixels outside the mask.
- Keep unrelated shadows on a separate layer so the old defective texture can be removed.
- Inspect the final `after_map` after compositing.

**Status.** Cause identified. A new local repair was attempted and still needs final QA confirmation.

### 5. Final selection skipped actual comparison

**Symptom**

The run produced multiple AI, Poisson and frequency-based candidates, but the selector always copied the predetermined `ai_clean_plate_visible_core_candidate.png`.

**Cause**

`tools/select_e21_final_cleanplate.py` contained a fixed `SELECTED` value. The other candidates received written rejection reasons without a consistent visual and quantitative comparison.

**Required changes**

- Reuse an existing visually correct texture source before generating alternatives.
- Compare candidates using identical crops of the final `after_map`.
- Check stone scale, orientation, joint continuity, lighting and unrelated shadows before selecting a candidate.
- Record the actual evidence for selection in metadata. Avoid presetting `selected_for_final=true`.

**Status.** Cause identified. A general fix is needed.

### 6. QA reached different visual conclusions on the same artifact

**Symptom**

One QA pass approved the appearance of `after_map`. The next rejected the unchanged file for a texture mismatch.

**Cause**

- QA runs with `memory="fresh"`.
- No fixed acceptance record carries hashes, approved regions and a final list of checks across reviews.
- The score is subjective. A sequence such as `82 → 84 → 82` cannot reliably measure progress.

**Required changes**

- Pass the same acceptance criteria to every retry.
- Include artifact hashes and a list of approved regions.
- When the hash is unchanged, require new specific evidence before reversing a completed check.
- Report all visible issues that must be fixed on the active artifact in a single pass.

**Status.** Cause identified. A general fix is needed.

### 7. The Results dialog mixed final and intermediate files

**Symptom**

The user saw the correct `cleanplate_retry_candidate_detail.png` in Results and reasonably assumed QA had rejected that image.

**Cause**

The dialog showed all `_generated_files` in a single list or gallery without labeling their roles. A diagnostic preview looked like the final result.

**Required changes**

Group files in Results by purpose.

1. **Final candidates for review** include `candidate_path`, `after_map.png`, `cutout_ai.png` and `review_board.png`.
2. **QA evidence** includes overlays, black, white, checkerboard and paving views, and local crops.
3. **Intermediate and rejected candidates** should appear later with a clear `Intermediate` label.

By default, Results should open the exact file that QA evaluated.

**Status.** Problem confirmed. The UI fix remains open.

### 8. Optimizer spent more than 39 minutes on a small local fix

**Symptom**

The user saw a long-running node. The active node was `Optimizer`. `Executor` was waiting.

**Work performed by Optimizer**

- Sent two AI image generation requests.
- Created 24 local clean plate variants.
- Wrote five one-off helper scripts.
- Tried combinations of feathering, scale, contrast and frequency settings.
- Reran the canonical driver, validators and QA rendering.

**Cause**

Optimizer treated a local repair as an exhaustive search. There was no rule to reuse an existing good candidate or finish when the first candidate passed all agreed visual checks.

**Reduce unnecessary work without a time limit**

- Try the best existing candidate first.
- Create another variant only to address a specific measurable defect.
- Reuse the canonical driver or a project tool when it already handles the operation.
- Inspect the final `after_map` after each candidate to avoid stockpiling alternatives.
- Stop exploring as soon as one candidate meets all acceptance criteria.
- Show the active node, current operation, number of candidates checked and latest generated file in the UI.

**Status.** Cause identified. Keep the run free of a fixed time limit.

### 9. Optimizer `success` did not guarantee a handoff

**Symptom**

The UI displayed `success` for Optimizer. The checkpoint still showed `request.type="calibration"` and the queue still pointed to Optimizer. New artifacts existed on disk, but the cycle had no record of another Executor or QA pass.

**Cause**

Completing an SDK call, writing artifacts and advancing the engine are separate events. The UI treated the first event as completion of the whole operation.

**Required changes**

- After `success`, write the Optimizer result to the checkpoint atomically.
- Create a `Optimizer → retry current task` transition receipt.
- Move the queue to Executor only after a successful write.
- Show separate states for `Optimizer analysis complete`, `Changes applied` and `Sent to Executor`.
- If the transition fails, enter `Pause · Attention` and explain why.

**Status.** Check after the current run finishes and fix the engine transition if needed.

## Correct E21 retry sequence

1. Read the previous QA verdict and isolate one specific defect.
2. Verify the hashes of approved artifacts and protect them from changes.
3. Start clean plate correction from the immutable source.
4. Reuse the successful AI candidate as the texture source.
5. Register it in source coordinates.
6. Repair the entire connected permitted region while matching the seams.
7. Restore exact source pixels outside `union_repair_mask`.
8. Preserve unrelated shadows on a separate layer.
9. Run the canonical `cut_step.py` once.
10. Check the validators and inspect the final `after_map` at 100% zoom.
11. Derive `overall.pass` from real checks. Leave manual approval to the reviewer.
12. Update the board, hashes and checkpoint atomically.
13. Pass the same final file to QA and Result.

## Completion criteria for the general fix

- Executor cannot return `Result TRUE` while any component has `pass=false`.
- Scripts cannot set `manual visual review=pass` on their own.
- A successful preview survives registration and compositing.
- The final `after_map` has no target-shaped patch, visible seam or other texture mismatch.
- QA evaluates the file shown to the user as final.
- Intermediate candidates carry clear labels.
- Reversing a verdict for an unchanged file requires new evidence.
- Optimizer skips completed checks and requires a specific reason for each new variant.
- After `Optimizer success`, a transition receipt guarantees that Executor receives the retry.
- Reserve `Pause · Attention` for genuine blockers. Keep `Stop` available at all times.
- Avoid a fixed 30-minute timeout.

## Key files to inspect

- `!_projects/ai-flow-20260821-162833/artifacts/sequential_extraction_all/position_01_E21/after_map.png`
- `!_projects/ai-flow-20260821-162833/artifacts/sequential_extraction_all/position_01_E21/review_board.png`
- `!_projects/ai-flow-20260821-162833/artifacts/sequential_extraction_all/position_01_E21/step_result.json`
- `!_projects/ai-flow-20260821-162833/artifacts/sequential_extraction_all/position_01_E21/qa/after_map_local_crop.png`
- `!_projects/ai-flow-20260821-162833/artifacts/sequential_extraction_all/position_01_E21/qa/cleanplate_retry_candidate_detail.png`
- `!_projects/ai-flow-20260821-162833/artifacts/sequential_extraction_all/position_01_E21/qa/cleanplate_retry_registered_detail.png`
- `!_projects/ai-flow-20260821-162833/tools/finalize_qa.py`
- `!_projects/ai-flow-20260821-162833/tools/sync_e21_retry.py`
- `!_projects/ai-flow-20260821-162833/tools/build_e21_cleanplate_visible_core.py`
- `!_projects/ai-flow-20260821-162833/tools/select_e21_final_cleanplate.py`
- `runs/20260824-120257-048090/flowai-checkpoint.json`
