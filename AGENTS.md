# AGENTS.md — telechat-latest

This project is indexed by **CodeGraph** (`.codegraph/`), a pre-built SQLite
knowledge graph of every symbol, edge, and file. Use it as cached intelligence
instead of re-deriving structure by reading/grepping files.

## Read code through CodeGraph FIRST

This project has a CodeGraph MCP server wired into the harness. Its single tool
is the DSH-qualified name:

- `mcp__codegraph__codegraph_explore` — **call this BEFORE `read`/`grep`/`bash`
  for almost any code question or edit.**

It is `read`-equivalent: one capped call returns the **verbatim, line-numbered
source** of the relevant symbols grouped by file (same `<n>\t<line>` shape `read`
gives — safe to `edit` from), PLUS the call path among them (including
dynamic-dispatch hops like callbacks, React re-render, JSX children that grep
can't follow) and a blast-radius summary of what depends on them. Reads are
sub-millisecond; the index lags writes by ~1s.

### When to call it

- **"how does X work", architecture, a bug, "where/what is X", surveying an area**
  → `mcp__codegraph__codegraph_explore` with a natural-language question or the
  relevant names. ONE call usually answers the whole question.
- **A flow / "how does X reach Y"** → name the symbols spanning the flow (e.g.
  `"mutateElement renderScene"`); it surfaces the path between them, dynamic
  dispatch included.
- **Reading or editing a file/symbol you can name** → put its name or path in
  the query; it returns that current line-numbered source with the call path
  and blast radius attached, so you don't `read` it separately. For an
  overloaded name it returns every matching definition in one call.
- **Need more?** Call it again with more specific names — treat the returned
  source as already `read`.

Pass `projectPath` (absolute, or any dir inside this project) only when the
session's default project isn't this one.

### Anti-patterns (do NOT do these)

- **Do not `grep` or `read` first** to find or understand indexed code — one
  `mcp__codegraph__codegraph_explore` returns the relevant symbols' source
  together in a single round-trip. Reach for raw `read`/`grep`/`bash` only to
  confirm a specific detail CodeGraph didn't cover, or for what it doesn't index
  (configs, docs, the `.codegraph/` dir itself, generated files).
- **Trust CodeGraph results — don't re-verify with grep.** They come from a full
  AST parse; re-checking with grep is slower, less accurate, and wastes context.
- **Don't reconstruct a flow by hand** — name the endpoints in one call and let
  it surface the path.

### Stall / staleness banners

- If a tool response starts with **"⚠️ Some files referenced below were edited
  since the last index sync…"**, the listed files are pending re-index — `read`
  only those specific files for accurate content. Every file NOT in that banner
  is fresh; keep trusting CodeGraph for it.
- A rarer **"⚠️ CodeGraph auto-sync is DISABLED…"** banner means live watching
  stopped entirely (whole index frozen) — until it clears, `read` files directly
  to confirm anything that may have changed.

### If CodeGraph reports the project isn't indexed

If a tool says there's no `.codegraph/` index, stop calling CodeGraph tools for
that project for the rest of the session and use built-in `read`/`grep`/`bash`
there instead. Indexing is the user's decision — mention `codegraph init` if it
comes up, but don't run it yourself.