# Flow authoring guides

Use these guides when building and reviewing a Flow or configuring the MCP authoring agent.

| Guide | What it covers |
| --- | --- |
| [Calibration](calibration.md) | Diagnose rejected attempts and approve changes to the executor and QA |
| [Deep research](deep-research.md) | Research by category with Markdown instructions, sources and QA |
| [Node and edge reference](../FLOWAI_NODE_GUIDE.md) | Node types, JSON fields, routing and validation |
| [User guide](../DOCUMENTATION.md) | Desktop UI, execution, pause, recovery and troubleshooting |

## Access through MCP

The server exposes Markdown files in this directory through `list_guides` and
`read_guide`. To add a guide, save a `.md` file here. The first level-one
heading becomes its title and the first paragraph becomes its description.
Use level-two headings for sections the agent can request separately through
`read_guide(name, section)`.

Useful additions include advice on choosing nodes, sample task prompts and
common graph design mistakes.
