# FlowAI workflow for game UI design

Specification dated August 25, 2026
Implemented with a reference cache, resumable STOP and checkpoints on August 25, 2026.
The August 25 mobile revision added portrait-only output, Photoshop rendering from the first step, ui_kit.json, layout manifests and art placeholders. The template and engine were updated that day as described in section 10. See `tests/test_mobile_revision.py` for tests.

## 1. Purpose

Build a specialized Flow from existing node types to create, restyle or edit individual game UI screens. Turn one request into an approved task list, create four PNG concepts, let the user select or combine them, build an editable PSD in Photoshop 2022, run technical QA and save lessons for future tasks.

The sole target is **portrait casual mobile game UI** in the illustrative 2.5D style described by `modern-ui`. The library of 66 references, QA criteria and state vocabulary all target this platform.

Use **Photoshop 2022 through COM/JSX** for all rendering. Concept Executor builds a layered document through the bridge described in section 6 and exports the PNG from it. PSD Builder refines the approved document to meet the requirements of section 6. The layout manifest records exact numeric geometry directly from the document.

Keep every generated file, including support files, in its project directory. Retain progress, selections and entered changes when FlowAI restarts or a dialog or GrillMe closes.

### 1.1. Out of scope

These exclusions define the limits of the deliverables and QA.

- Atlases, sprite packing, @2x/@3x variants and engine metadata belong to the project's asset pipeline.
- Localized renders are excluded. The text expansion allowance in section 2.2 still applies.
- Animation and motion design fall outside the static PSD deliverable and its QA.
- Tablet and landscape layouts.
- Illustrated characters, props and painted backgrounds. Follow the placeholder rule in section 2.2.

## 2. User requirements

- Enter the initial prompt once and reuse it to build tasks.
- UI Planner derives tasks from the prompt, attached references, local profile and global `modern-ui` skill (the canonical hyphenated name for the proposed `modern_ui`).
- Before starting tasks, show the plan and assumptions. Allow the user to edit them or return the plan to Planner.
- Freeze the approved plan in the checkpoint. Retain it through retries and restarts.
- One Tasks Manager task covers one logical screen and all its applicable states.
- Start a new design with a UI kit task. Derive the kit from supplied references for a restyle. In both cases, the task emits style tokens in `ui_kit.json`. Each subsequent screen task includes `ui_kit_ref` and adheres to those tokens.
- Concept Executor produces exactly four variants, V01–V04. Each has two PNGs, `V0N.png` for the full canvas in the main state and `V0N_board.png` for the review board with previews of the other states. Approve and hash only `V0N.png`, recording the hash in `approved_artifact_hash`. Use the board for selection and state QA.
- Alongside each variant, Executor writes `layout_manifest.json` with exact geometry from Photoshop. Include a bounding box, role, anchor, states and separate `tap_box` and `text_box` for each interactive element, plus nine-slice margins for scalable panels.
- For illustrated areas such as characters, props, painted backgrounds and textures, place a labeled art placeholder layer in the correct bounds and include a brief in `art_requests.json`. Use a finished asset from `references/art/` when available. QA can flag a missing, misplaced or undocumented placeholder. A missing final illustration alone does not fail QA.
- The user can choose one, several or none of the variants.
- For multiple selections, the user explains which parts to take from each. Executor produces one Synthesis variant with the same screen, board, layout manifest and layered document as a concept. Run separate QA and obtain confirmation of its PNG before PSD Builder refines the document under section 6.
- If no variant is suitable, collect the user's changes and begin another PNG round.
- After one PNG is approved, deliver one editable PSD per screen in Photoshop 2022. Builder reopens the layered source of the approved `V0N.png` and refines it to meet section 6.
- QA checks the PSD first. The user must then confirm the result.
- Builder can fill hidden areas such as the background under a button on its own layer. The visible composite with layers enabled must match the approved `V0N.png`. Exclude the review board from this comparison because it includes multiple states.
- Executor has no time limit. Enter `Pause · Attention` on two consecutive reports of the same blocking defect or when a previously resolved defect returns.
- STOP is available during execution, Pause and Attention. The first press interrupts
  the active turn, requeues the node with its inputs and saves a
  `stopped_resumable` checkpoint. The best versioned local candidate remains on
  disk. A second press closes the transport while preserving the checkpoint
  and task progress. Discarding progress requires a separate confirmation.
- QA and user reviews automatically update local project knowledge.
- Changes to the global `modern-ui` skill require separate user confirmation. Changes to the reference library do not automatically rewrite its analysis.

### 2.1. Approved UI reference library

Use `C:\FlowAI-Resources\UI_refs` as the source. The originally supplied path `C:\FlowAI-Resources\UI\_refs` did not exist, so the Flow uses the existing `UI_refs` folder without duplicating the library. The published examples use portable sample paths.

A one-time analysis covered 66 images in six families, Clash Royale, Flambe, Merge Restyle, Pop Flow Odyssey, Royal Match and Tasty Travel. The results were saved in the following directory.

```text
C:\FlowAI-Resources\skills\modern-ui\
  SKILL.md
  references\ui-reference-analysis.md
  references\reference-manifest.json
  references\contact-sheets\
  scripts\build_reference_cache.py
```

The library's SHA-256 is `efb174469a315311007dda9aea6d8ee12c7bd8566ca0debbd1bf11178e10b6b4`.

Use the saved analysis for new designs. Planner selects a primary reference family and at most two supporting traits **once for the entire project** and records them in `ui_project_spec.art_direction`. Every task inherits this choice, keeping the shop and level completion screens consistent. Executor and QA receive a `reference_analysis_receipt` with the analysis path, file count and library hash. The `modern-ui` skill requires reading this file before making style decisions. Keep the full text outside the prompt to save context. Reuse the analysis of the 66 images and consult individual originals only when the active task needs a specific visual comparison.

Each style-aware agent node defines a `reference_cache`.

```json
{
  "mode": "sha256_once",
  "source_dir": "C:\\FlowAI-Resources\\UI_refs",
  "manifest_path": "C:\\FlowAI-Resources\\skills\\modern-ui\\references\\reference-manifest.json",
  "analysis_path": "C:\\FlowAI-Resources\\skills\\modern-ui\\references\\ui-reference-analysis.md",
  "library_sha256": "efb174469a315311007dda9aea6d8ee12c7bd8566ca0debbd1bf11178e10b6b4"
}
```

FlowAI verifies per-file SHA-256 values once per runner and reuses the receipt across nodes with the same cache. This freshness check requires no new AI analysis. If a reference is added, removed or modified, the Flow enters `Pause · Attention` with type `reference_analysis_attention` and requests a controlled, one-time update of both manifest and analysis.

Treat the `UI_refs` directory and global skill as read-only sources. Store all run outputs, local knowledge, temporary files and artifacts in the project workspace.

### 2.2. Mobile constraints

Account for these constraints before approving a concept. Later steps cannot recover missing space. Planner may override the defaults based on the brief, but must record any changes in `assumptions`.

**Canvas.** Start at `1080×1920`, a 9:16 design with the least vertical space in the supported range. Taller devices add vertical space. To support `9:16 … 9:21`, give every element an explicit `anchor` at the top, bottom, center or edges.

**Safe area.** Reserve `top 132`, `bottom 100`, `left 0` and `right 0` px from the respective edges of the design canvas. Leave the top clear for cutouts or Dynamic Island and the bottom for the home indicator. Keep critical controls such as Close, Back, primary actions and currency counters outside these strips. Decoration may extend into them.

**Touch targets.** Aim for at least `144×144` px. A design width of 1080 px at 360 dp gives 3 px per dp, so `48 dp × 3 = 144`. The absolute lower bound is 132 px (44 pt). Leave at least 24 px between adjacent touch targets. Verify the dimensions from `tap_box` in the layout manifest.

**States.** Use the fixed vocabulary from `modern-ui`, covering `default`, `pressed`, `disabled`, `selected`, `locked`, `claimed`, `available`, `insufficient_currency`, `loading`, `empty` and `error`. Exclude pointer-specific states (`hover`, `focus` and `mouse-over`) from this touch workflow. The element's role in the layout manifest determines which states are required.

| Element role | Required states |
|---|---|
| Any button | `default`, `pressed`, `disabled` |
| Purchase or currency spending control | Button states plus `insufficient_currency` |
| Collectible or progression element | Button states plus `locked` and `claimed` |
| Toggle, tab or card selection | Button states plus `selected` |
| List or data container | `default`, `loading`, `empty` |

Plan QA can now identify missing applicable states directly from the roles.

**Text expansion.** Allow at least 30% additional string length for localization. Keep PSD text in editable type layers, separate from button or panel rasters. Record `text_box` separately from `tap_box` in the manifest. Text touching the box edges is a blocking defect.

**Nine-slice scaling.** Give each stretchable panel or button a uniform center and record its margins in the layout manifest. Decide how it will stretch at the concept stage, before drawing the component.

## 3. Flow architecture

```text
Entry Prompt
  ↓
UI Planner
  ↓
Plan QA
  ↓
Plan Approval
  ├─ changes requested → UI Planner
  └─ confirmed → Dynamic Tasks Manager
                         ↓
                  Concept Executor
                         ↓
                     Concept QA
                         ↓
                  Variant Selection
                  ├─ none → Concept Executor
                  ├─ one → PSD Builder
                  └─ multiple → Synthesis Executor
                                      ↓
                                  Synthesis QA
                                      ↓
                              Synthesis Approval
                              ├─ changes requested → Synthesis Executor
                              └─ approved → PSD Builder
                                                ↓
                                             PSD QA
                                                ↓
                                        Asset Approval
                                        ├─ changes requested → PSD Builder
                                        └─ approved → Tasks Manager

UI Knowledge Curator is a Work Reviewer that summarizes the run once at the end. Result nodes with `learning_enabled` record lessons immediately after each QA or user decision.
```

Reuse the following node types.

- `Prompt Reviewer` as UI Planner
- `Tasks Manager` as Dynamic Tasks Manager
- `Executor` as Concept Executor, Synthesis Executor and PSD Builder
- `Task Reviewer` as Plan QA, Concept QA, Synthesis QA and PSD QA
- `Result` in `plan_approval`, `variant_selection` and `asset_approval` modes
- `Work Reviewer` as UI Knowledge Curator

## 4. Data contracts

### 4.1. UI project spec

UI Planner returns the following JSON.

```json
{
  "verdict": true,
  "ui_project_spec": {
    "operation": "create|restyle|modify",
    "platform": "portrait_mobile",
    "engine_profile": "baseline|unity|unreal|custom",
    "canvas": {
      "width": 1080,
      "height": 1920,
      "aspect_range": ["9:16", "9:21"],
      "safe_area": {"top": 132, "bottom": 100, "left": 0, "right": 0}
    },
    "art_direction": {
      "primary_reference_family": "clash-royale|flambe|merge-restyle|pop-flow-odyssey|royal-match|tasty-travel",
      "supporting_traits": ["string"],
      "summary": "string"
    },
    "ui_kit": {"path": "tasks/<ui-kit-task>/ui_kit.json", "sha256": "HEX"},
    "constraints": ["string"],
    "references": ["relative/project/path"],
    "assumptions": ["string"],
    "tasks": [
      {
        "id": "stable-id",
        "title": "Screen title",
        "prompt": "Self-contained executor prompt",
        "screen": "screen-id",
        "states": ["default", "pressed", "disabled"],
        "anchor_plan": "string",
        "ui_kit_ref": {"path": "tasks/<ui-kit-task>/ui_kit.json", "sha256": "HEX"},
        "acceptance_criteria": ["string"],
        "attachments": ["relative/project/path"],
        "export_profile": "baseline|sliced"
      }
    ]
  }
}
```

The only supported `platform` is portrait mobile (section 1). Plan QA rejects a missing or different value.

Choose `art_direction` once per project. Set `ui_kit` after completing the first task (UI kit) and keep it fixed. Each screen task repeats this value in `ui_kit_ref` so Executor can process the task independently of the full specification.

`states` must be a subset of the vocabulary in section 2.2 with the required minimum determined by element roles. In `export_profile`, `baseline` exports state PNGs at design resolution. `sliced` also includes nine-slice margins for scalable elements.

Tasks Manager accepts `task_source: input_once`. On its first execution, normalize `ui_project_spec.tasks` and save `ui_plan_snapshot`, `ui_plan_hash` and the frozen task list in the checkpoint. Subsequent runs through the manager read only the snapshot.

### 4.2. Variant manifest

```json
{
  "task_id": "string",
  "round_id": "round-001",
  "variants": [
    {
      "variant_id": "V01",
      "path": "tasks/<task>/concepts/round-001/V01.png",
      "sha256": "HEX",
      "board_path": "tasks/<task>/concepts/round-001/V01_board.png",
      "board_sha256": "HEX",
      "layout_manifest_path": "tasks/<task>/concepts/round-001/V01_layout.json",
      "psd_path": "tasks/<task>/concepts/round-001/V01.psd",
      "direction": "short description",
      "qa_status": "pending|passed|failed",
      "supersedes": null
    }
  ]
}
```

`path` is the main-state screen at full canvas size. It is the canonical artifact shown by `variant_selection`, hashed in `approved_artifact_hash` and compared with the PSD composite.

`board_path` is a review board with the same screen and previews of the other applicable states. Users can consider the states when choosing a variant and Concept QA can assess them. Exclude it from composite matching.

`psd_path` identifies the layered document used to export both PNGs. PSD Builder continues from this document after approval, preserving a direct link between the approved screen and the final composite.

All four variants share the same function, content, canvas, states and art placeholder bounds. Vary the composition, hierarchy, shape language, materials and decoration. Photoshop renders these five design choices, so illustration placeholders still allow a meaningful comparison.

Concept QA returns an overall `verdict` and `variant_reviews`. If only V03 fails, the next contract carries `retry_variant_ids: ["V03"]` and freezes the other hashes. Executor must preserve approved variants.

### 4.2.1. Layout manifest

Store `V0N_layout.json` alongside each `V0N.png`. It extracts geometry directly from the Photoshop document for numeric checks of the mobile rules in section 2.2.

```json
{
  "variant_id": "V01",
  "canvas": {"width": 1080, "height": 1920},
  "safe_area": {"top": 132, "bottom": 100, "left": 0, "right": 0},
  "elements": [
    {
      "id": "btn-play",
      "role": "button|purchase|collectible|toggle|list|label|decor|art_placeholder",
      "tap_box": {"x": 0, "y": 0, "w": 0, "h": 0},
      "text_box": {"x": 0, "y": 0, "w": 0, "h": 0},
      "anchor": "top|bottom|center|left|right|top-left|top-right|bottom-left|bottom-right",
      "states": ["default", "pressed", "disabled"],
      "nine_slice": {"left": 0, "top": 0, "right": 0, "bottom": 0},
      "critical": true
    }
  ],
  "art_requests_path": "tasks/<task>/concepts/round-001/art_requests.json"
}
```

- Require `tap_box` for each interactive role, `text_box` for elements containing text and `nine_slice` for scalable elements. Mark controls that must avoid reserved strips with `critical: true`.
- QA checks `tap_box ≥ 144×144` (absolute minimum 132), at least 24 px between adjacent `tap_box` regions, critical elements within the usable area, an `anchor` on each element, role-appropriate `states` from section 2.2 and text clear of the `text_box` edges.
- Cross-check the manifest against the PNG. An element missing from the render or a visible control missing from the manifest is a blocking defect.
- `art_requests.json` contains briefs for illustration placeholders with an ID, bounds, art description and a link to an existing asset in `references/art/` if available.

### 4.3. Result response

Every specialized Result returns the following.

```json
{
  "action": "approve_plan|select_variants|continue|continue_with_feedback",
  "selected_variant_ids": ["V01"],
  "selection_mode": "none|single|multiple",
  "note": "string",
  "approved_artifact_hash": "HEX",
  "approved_plan": {}
}
```

`plan_approval` displays an editable JSON plan. `variant_selection` shows checkboxes, previews and descriptions of V01–V04. `asset_approval` displays PSD QA, rendered previews, the PSD, exports and manifest. It permits overrides only for `visual_preference`.

### 4.4. QA schema

```json
{
  "verdict": false,
  "score": 0,
  "reason": "string",
  "issues": [
    {
      "defect_id": "stable-id",
      "category": "visual_preference|visual_mismatch|technical_blocker|missing_requirement",
      "severity": "info|warning|blocking",
      "description": "string",
      "target_files": ["relative/path"],
      "must_fix": "concrete action"
    }
  ],
  "must_fix": ["string"],
  "evidence_files": ["relative/path"]
}
```

A passing score alone is insufficient. Any blocking issue requires `verdict=false`. Only `visual_preference` is eligible for user approval. `visual_mismatch`, `technical_blocker` and `missing_requirement` cannot be overridden.

Classify violations of section 2.2 as `technical_blocker`. These include small touch targets, critical controls inside reserved strips, missing anchors, insufficient text space, pointer states or deviations from `ui_kit.json` tokens. A 118 px button is difficult to tap. It cannot be dismissed as a `visual_preference`. The existing `technical_blocker` category already prevents an override.

When `severity` is absent, default `visual_preference` to `warning` and all other categories to `blocking`. This preserves the intended override for preferences. Explicit `blocking` severity still blocks approval for `visual_preference` because QA specified it deliberately.

## 5. Result, checkpoints and retry protection

- `Result.confirmation_mode`: `standard|plan_approval|variant_selection|asset_approval`.
- `Result.confirmation_ports` lists the ports that open a dialog. It defaults to `true,false`. The UI template uses `true` to route technical failures directly back to Executor.
- Result drafts store the note, selected variant IDs, edited plan and GrillMe state.
- Only a Result with `final_task_result: true` issues a trusted Tasks Manager receipt. Intermediate Plan, Variant and Synthesis results leave the task open.
- For each result and task, retain the latest defect IDs, all previously observed IDs and the score. Raise a `retry_attention` intervention when the same blocking defect appears on consecutive reviews (`retry_guard_threshold` defaults to 2) or a resolved defect returns. A lower score alone can reflect a new finding and is insufficient to establish a regression.
- Attention preserves the queue, pending inputs, outputs, history, files and drafts.
- Resumable STOP interrupts the active turn, requeues the node and inputs and
  saves `stopped_resumable` state. Select Run to continue immediately or resume
  after restarting FlowAI. Even forcibly closing the transport preserves the
  checkpoint. Only the separate Discard command clears it.
- Skip the Work Reviewer summary for stopped runs because work is incomplete.
- A STOP request releases the pause barrier so it can reach the runner.
  Ignore subsequent Pause requests after STOP.

## 6. Photoshop and PSD files

Photoshop 2022 renders the entire Flow from initial concept to final PSD (section 1). The Photoshop adapter performs these operations.

- Check Windows, Photoshop 2022 and COM before the first Concept Executor. Even the first concept round requires Photoshop.
- Create runtime JSX only under `<project>/.flowai/runtime/`.
- Run JSX through Photoshop COM without opening a shell console.
- Remove the previous validation report before launching to ensure the next report belongs to this run.
- Reopen the PSD and collect the validation report.
- Extract the layout manifest (section 4.2.1) from actual layer bounds with every screen render. Avoid geometry inferred from agent memory.
- Require a real PSD document. Art placeholder layers inside that document are allowed.
- Raise a blocking Attention request if Photoshop, a font or a required resource is missing.

PSD Builder opens the selected variant's `psd_path`, the exact source of the approved PNG.

PSD requirements

- One PSD per screen.
- Groups for Background, Frame, Header, Content, Controls, Icons, Text and States.
- Editable text, buttons, panels, icons and state groups.
- Keep all text in live type layers, separate from control rasters (section 2.2, text expansion).
- Use individual raster Smart Objects for complex illustrations and textures. Label art placeholders with `ART_` and match them to `art_requests.json`.
- Give scalable panels and buttons uniform centers suitable for nine-slice scaling and record their margins in the layout manifest.
- Create Layer Comps for states.
- Restore the background beneath separated elements.
- Match the composite to the approved `V0N.png` and exclude the board.
- Resolve all broken links.
- Export state PNGs and update the layout and asset manifests.

## 7. Local learning

```text
learnings/
  ui_learnings.jsonl
  ui_project_profile.md
  skill-proposals/
```

`ui_learnings.jsonl` is an append-only log of structured QA events and user reviews. `ui_project_profile.md` holds the current local profile. A Result node with `learning_enabled` updates both files after each QA or user decision. After PSD approval, Curator may draft a diff in `skill-proposals/`. Changes to the global `modern-ui` skill require explicit user approval.

Instruction priority, highest first

```text
Current user corrections
→ Approved task and specification
→ Local ui_project_profile
→ Global modern-ui
→ recommendations QA
```

## 8. Project directory structure

```text
project/
  ui_project_spec.json
  references/
    art/                      ← Finished illustrations, when available
  tasks/<ui-kit-task>/
    ui_kit.json               ← Style tokens for palette, radii, borders, typography and materials
  tasks/<task-id>/
    concepts/round-001/
      V01.png                 ← Main screen state and canonical artifact
      V01_board.png           ← State board for selection and QA only
      V01_layout.json         ← layout manifest (`4.2.1)
      V01.psd                 ← Layered source for PSD Builder
      V02.png … V04.psd
      art_requests.json
      manifest.json
    synthesis/
    psd/
    exports/
    qa/
  learnings/
    ui_learnings.jsonl
    ui_project_profile.md
    skill-proposals/
  .flowai/runtime/
```

Normalize every output path relative to the project workspace. Reject absolute paths and `..` segments that escape it. Preserve earlier rounds.

## 9. Acceptance criteria

- An incomplete Entry Prompt produces an editable plan with explicit assumptions. Apply the defaults from section 2.2 and list any overrides in the assumptions.
- Plan QA blocks a `platform` other than `portrait_mobile` and any pointer-specific states.
- Recover a confirmed plan on restart without rerunning Planner.
- Tasks Manager processes the UI kit and screen tasks in sequence. The first task creates `ui_kit.json` and subsequent tasks carry its hash in `ui_kit_ref`.
- Use a single `primary_reference_family` for the project. Concept QA blocks deviations from `ui_kit.json` tokens.
- Planner, Executor and visual QA reuse the stored `modern-ui` analysis of 66 references without repeating the full analysis.
- An unchanged library gets a SHA-256 cache hit. Added, removed or changed files trigger `reference_analysis_attention` before style work begins.
- Concept Executor produces exactly V01–V04. Each variant has a screen `V0N.png`, board `V0N_board.png`, `V0N_layout.json`, `V0N.psd` and a manifest with hashes.
- Use numeric layout checks to catch section 2.2 violations, including touch targets under 144 px, critical controls in reserved strips, missing anchors and insufficient text space. Classify them as `technical_blocker` with no override.
- Label art placeholders and include a brief in `art_requests.json`. A missing or undocumented placeholder fails QA. An unfinished illustration alone is acceptable.
- A failed V03 preserves the hashes of V01, V02 and V04.
- Support single selection, multiple selection with Synthesis and rejection of all variants with feedback.
- Closing Result or GrillMe preserves checkbox selections, plan edits and notes.
- GrillMe feedback reaches the correct Executor through FALSE.
- PSD Builder refines the approved `V0N.psd`. The file opens in Photoshop with the required groups, editable layers and Layer Comps.
- Restore hidden backgrounds below separated elements. Match the visible composite to the approved `V0N.png`, excluding the board.
- Keep all text editable and record nine-slice margins for scalable elements with uniform centers.
- Allow overrides only for eligible visual preferences. Technical blockers remain binding.
- A second occurrence of the same defect ID or the return of a resolved defect triggers `Pause · Attention` while preserving progress. A score decrease alone is insufficient.
- STOP works while running, paused or in Attention. When paused, it stops the Flow immediately without waiting for Resume.
- After a resumable STOP, users can continue in the same session or after restarting FlowAI.
- Keep all artifacts and runtime files in the project workspace.
- Update local learning files automatically. Confirm any global skill change first.
- Validate the UI Flow template. Use lanes and control points to minimize or eliminate edge crossings.
- Keep static Tasks Manager nodes and standard Result nodes compatible without migrating older Flows.

## 10. Mobile revision implementation changes

Implemented August 25, 2026. The prompts enforce these rules because [ui_workflow.py](../../../flowai/ui_workflow.py) does not check `states` or `canvas` here. Use `photoshop_preflight` for a Photoshop availability check before concept nodes. `photoshop_required` also requires a final `.psd` in `candidate_path`, which a concept node returning a variant manifest cannot provide.

`examples/game_ui_workflow.flowai.json`:

- **ui-entry** states the fixed portrait mobile target and asks only for size, screens, style and references.
- **ui-planner** sets one family per project, uses section 2.2 defaults for canvas and safe area, records overrides in assumptions and follows the state vocabulary and role table. Start with a UI kit task that produces `ui_kit.json`. Include `ui_kit_ref` and `anchor_plan` on every screen task. Exclude pointer states.
- **plan-qa** blocks `platform != portrait_mobile`, pointer states, missing canvas defaults, an absent UI kit task and per-task family selection.
- **concept-executor** renders through Photoshop COM (section 6) and produces `V0N.png`, `V0N_board.png`, `V0N_layout.json`, `V0N.psd` and `art_requests.json` for each variant. Extend `output_schema` with `board_path`, `board_sha256`, `layout_manifest_path` and `psd_path`.
- **concept-qa** checks geometry numerically against the manifest per section 4.2.1 and verifies `ui_kit.json` tokens. Section 2.2 violations are a `technical_blocker`.
- **synthesis-executor / synthesis-qa** use the same variant contract as concepts.
- **psd-builder** continues from `V0N.psd`. Preserve live text, uniform centers and margins for scalable elements.
- **psd-qa** compares the composite to `V0N.png` and checks live type, `ART_` layers against `art_requests.json` and the updated layout manifest.

FlowAI implementation notes

- Check Photoshop 2022 and COM before the first Concept Executor (section 6).
- `find_variants` in [ui_workflow.py](../../../flowai/ui_workflow.py) copies arbitrary variant keys. Cover the new fields with a test.
- Optional improvement. Filter the state vocabulary when normalizing `ui_project_spec.tasks` in the `normalize` path. This makes the contract independent of prompt compliance.
