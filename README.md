# FlowAI

Build a workflow for Codex agents on a visual canvas. Connect a task queue to
an executor, send its output for review, and route rejected work back with
specific corrections. Stop a long run and resume it later from a checkpoint.

FlowAI is a Windows desktop application. Each agent has its own model, prompt,
memory policy, skills and file permissions. Start with a template, draw the
graph yourself, or let the built-in authoring agent assemble it from a request.

**Version 0.4.0** · **Flow format 2**

[User guide](DOCUMENTATION.md) · [Node and edge reference](FLOWAI_NODE_GUIDE.md) ·
[MCP guides](guides/README.md) · [Example workflows](examples/)

```mermaid
flowchart LR
    T[Tasks Manager] -->|NEXT| E[Task Executor]
    E --> Q[Task Reviewer]
    Q --> R{Result}
    R -->|FALSE · revise| E
    R -->|TRUE · accepted| T
    R -->|EXHAUSTED · record failure| T
    T -->|DONE| F[Final stage]
```

## Install on Windows

You need Python 3.10 or later on `PATH`, PowerShell, internet access for
installation and agent calls, and a ChatGPT account with access to Codex.
FlowAI uses your saved Codex sign-in through the local SDK and app server.
Model execution takes place in the cloud. FlowAI does not ask for a separate
API key.

1. Clone or download this repository and open PowerShell in its root directory.
2. Run the installer.

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```

3. Open **FlowAI.lnk**, the Start menu shortcut or **start-flowai.cmd**.
4. Choose **Sign in to ChatGPT** and follow the instructions in your browser.

For startup diagnostics, run `.\.venv\Scripts\python.exe -m flowai` in PowerShell.

## Create a Flow

1. Choose **File → New** (`Ctrl+N`). Start with **Starter Flow** or choose
   **Build with AI**. Use **Edit Flow** to revise an existing graph.
2. Describe the task in **Entry prompt** and add any attachments.
3. Select **Task Executor** and choose a model under **Parameters → Model**.
   Choose **Task Reviewer** to set the acceptance criteria.
4. Set branch limits and optional manual confirmation on **Result**.
5. Save the Flow in its own directory with `Ctrl+S`. Choose **Run**.
   You can clarify requirements with GrillMe before the agents start.

The model menu reads the local Codex catalog when you open it. It also
accepts custom model IDs and preserves saved choices. The built-in list
covers GPT-6.3 Astra, GPT-6.2 Astra and Sol, GPT-6.1 Terra and Sol,
GPT-6 Astra, Sol and Luna, and the existing GPT-5.6 options. Model access
depends on the account. See [model selection](DOCUMENTATION.md#sign-in-and-models).

## Node types

| Node | Role |
| --- | --- |
| Entry prompt | Provides text, JSON data and attachments |
| Tasks Manager | Sends each task through `NEXT` and signals `DONE` after the queue ends |
| Prompt Reviewer | Refines the request using the downstream graph |
| Task Executor | Performs the work and creates artifacts |
| Task Reviewer | Returns a structured QA verdict with a score and findings |
| Result | Applies pass limits, requests confirmation and selects a branch |
| Calibration Stop | Analyzes rejected attempts and proposes changes before a retry |
| Work Reviewer | Reviews the activity log after the run. It has no ports |

For a queue, connect `TRUE` back to Tasks Manager and `FALSE` to the executor
for revision. Optionally connect `EXHAUSTED` to the manager to record a failed
task and advance. Check individual task statuses before reporting success.
`DONE` means the queue has ended.

## Running and recovering work

- **Separate workspaces** keep their own canvases, logs and undo history.
  Switching projects keeps background runs active.
- **Pause** lets the current turn finish. **Stop** interrupts an active turn
  and saves progress. Use **Run** to resume. The **Run** menu also lets you
  restore progress from the latest log or discard a checkpoint.
- **Attention** marks a project or node that needs a decision. Use **Retry QA**
  for an invalid review contract. A contradictory verdict cannot select a route.
- **Files** lists generated artifacts. **Stats** shows attempts, time, tokens
  and context usage. Work Reviewer can produce a Markdown report.
- **View → Animations** switches between smooth and minimal motion.
  **View → Restore project panel to bottom** recovers a hidden or misplaced
  project panel without removing any saved projects.

## Examples and guides

| Resource | Purpose |
| --- | --- |
| [Basic QA loop](examples/review_loop.flowai.json) | Return rejected work to the executor |
| [Game UI workflow](examples/game_ui_workflow.flowai.json) | Create PNG concepts, select variants, build a PSD and review it |
| [Deep research](guides/deep-research.md) | Collect sources, review each category and synthesize findings |
| [Calibration](guides/calibration.md) | Diagnose rejected attempts and approve edits |
| [Node reference](FLOWAI_NODE_GUIDE.md) | Learn the JSON fields, ports, mappings and validation rules |

Copy each example into a separate project directory. Before running the
Game UI example, replace its sample paths with your own reference folder,
skill and analysis files. This example requires a compatible Photoshop
installation. The repository does not include those resources.

## MCP server

Start the bundled authoring server from the repository root.

```powershell
.\.venv\Scripts\python.exe -m flowai.mcp
```

An external agent can inspect node schemas, edit drafts, validate graphs and
save `.flowai.json` files. Use `list_guides` and `read_guide` to access the
bundled Markdown guides. Start the resulting workflow in the desktop application.

## Development

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q
```

`FLOWAI_FAKE_CODEX=1` simulates agent responses for runner tests. A simulated
run can verify routing and persistence but cannot establish live model access.

Find application logs through **Help → Open log folder** or under
`%LOCALAPPDATA%\FlowAI\logs`. The project's `runs/` directory may contain
prompts, model responses and local paths. Review these files before sharing a
project. Codex credentials are separate from the Flow file.

[Development notes and historical plans](docs/README.md)
