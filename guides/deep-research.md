# Deep research in FlowAI

Split a broad question into tasks, collect evidence for each one, review it
and combine the accepted findings. This pattern uses the ordinary Task
Executor and Task Reviewer nodes in FlowAI 0.4.0.

## Check available tools

Research uses instructions and the tools available in the agent's Codex
environment. FlowAI has no dedicated Deep Research node, button or API
connector. Choosing a model or naming the Flow does not enable web search.

The **Skills** field lists local skills under `%USERPROFILE%\.codex\skills`.
A plugin's cached skill might be absent. If you already have its `SKILL.md`,
add it under **Markdown instructions**. FlowAI reads its text into the node's
persistent instructions. This does not install tools, a browser or a plugin.

## Prepare the project

1. Create a folder for the Flow. Under `brief/`, describe the product, audience,
   development stage, budget and unknowns. Label assumptions.
2. Place research instructions in `instructions/deep-research/` or specify an
   installed skill. Make sure files referenced by those instructions exist
   and are readable.
3. Check which search and source-reading tools the agent may use. Respect
   the project's network restrictions.
4. Define the deliverables for each category, including a report, sources,
   search log, prioritized recommendations and evidence gaps. Use a separate
   `artifacts/<task-id>/` directory for each category.

After creating the instruction files, start with these executor settings.

```json
{
  "prompt_source": "input",
  "sandbox": "workspace-write",
  "memory": "task_thread",
  "instruction_files": [
    "instructions/deep-research/SKILL.md",
    "instructions/research-protocol.md"
  ],
  "output_format": "json"
}
```

Select a model and reasoning effort supported by your account. With
`task_thread`, retries retain context for the current category and the next
category starts separately. Give QA read-only access, the active task's
criteria and its own review instructions. Attach research skills separately
to the reviewer if needed.

## Route the work

```mermaid
flowchart LR
    T[Tasks Manager] -->|NEXT| E[Research Executor]
    E --> Q[Task Reviewer] --> R{Result}
    R -->|FALSE| E
    R -->|TRUE| T
    R -->|EXHAUSTED| T
    T -->|DONE| S[Synthesis Executor] --> V[Final QA] --> F{Final Result}
```

| Edge | Mapping |
| --- | --- |
| Tasks Manager.NEXT → Research Executor | `data.prompt → prompt` |
| Research Executor → Task Reviewer | `data → work` |
| Task Reviewer → Result | `data → review` |
| Result.FALSE → Research Executor | `data.retry_context → prompt` |
| Result.TRUE or EXHAUSTED → Tasks Manager | `data → input` |
| Tasks Manager.DONE → Synthesis Executor | `data → input` |

When the manager feeds the executor directly, set `criteria_node` on
Task Reviewer to the manager ID so QA checks the active category. If a
Prompt Reviewer comes between them, its refined prompt can supply the criteria.

Use `EXHAUSTED` only if the Flow should continue after a failure. The synthesis
stage must inspect every task status and report missing coverage. `DONE`
confirms the end of the queue. Some tasks may still have failed.

## Specify evidence requirements

- Record the URL, author or organization, publication date and access date
  for each source. Prefer official documentation for platform policies.
- Distinguish documented facts, an author's experience and your own
  conclusions. Explain conflicting evidence and uncertainty.
- For videos, record title, channel, URL, date, useful timestamps and the
  material you inspected. Identify whether a claim comes from playback,
  captions or the description.
- Connect recommendations to the product, priority, effort and a measurable
  outcome. Mark inaccessible evidence as a gap.
- Keep a query log and define the topics, time span, languages and minimum
  coverage that determine when to stop.
- Use public professional pages for author contact information. Compiling a
  list does not authorize sending messages, emails or game keys.

QA should inspect the files and evidence against the requirements.
A passing verdict needs consistent `verdict`, `score`, `issues` and `must_fix`.
A `missing_requirement` blocks acceptance even at warning severity.
See [QA and retries](../DOCUMENTATION.md#qa-and-retries).

## Before a long run

Validate the graph and try a small task to check file access and the approved
research tools. `FLOWAI_FAKE_CODEX=1` can exercise routing but cannot verify
live search or research quality. When recency matters, check whether the QA
cache might reuse an assessment of unchanged local files.

Store large reports on disk. Pass the task ID, a summary, actual output paths
and status between nodes. The synthesis stage should read the accepted reports,
resolve contradictions and produce an action plan.
