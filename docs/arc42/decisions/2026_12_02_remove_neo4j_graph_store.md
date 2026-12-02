# Remove Neo4j and the mem0 Graph Store

## Status

Accepted (bbvch-ai/aihub-core-private#541). Supersedes the graph-store part of
`2026_07_07_disable_graph_store_for_user_memory` and the Neo4j part of `2025_12_18_adopt_mem0_for_agent_memory`.

## Context

Neo4j was the graph backend for mem0. ADR `2026_07_07_disable_graph_store_for_user_memory` and its 2026-08-26
amendment (#1179, #1713) took agent memory off it, because the graph branch dominated write latency and added about
1.9 s to every organization-memory read. Only the API's user- and organization-memory endpoints still enabled it, because
`Mem0Settings.get_config()` defaulted to the graph.

So the platform still ran, backed up, patched and licence-tracked a graph database that no agent used:

- one container in every compose variant (Community Edition 5.26, GPL-3.0, with a JVM workaround for CVE-2026-114938);
- an offline backup handler running `neo4j-admin` in a sibling container, and a restore check requiring its dump;
- the `neo4j`, `langchain-neo4j` and `rank-bm25` dependencies, which pulled in the LangChain and LangGraph stack;
- `NEO4J_*` settings injected into twelve services.

Epic bbvch-ai/aihub-core#1710 already lists relationship graphs and their database as out of scope: semantic retrieval
over one substrate covers the recall the platform needs, and nothing ever traversed the graph.

## Decision Drivers

- Nothing reads the graph except the memory-store graph views, and no one relies on the data.
- Each extra stateful service costs backups, upgrades, CVE follow-up and licence review.
- Memory deletion through the API must reach every store that holds a user's facts. A graph that only some paths write
  to makes that hard to guarantee.

## Decision

Remove Neo4j from the platform in one change:

- mem0 is always built without a graph store. `Mem0Settings.get_config()` no longer takes `enable_graph`,
  `Neo4jSettings` and the patched mem0 graph are deleted, along with the three graph prompts.
- The Neo4j service, its `NEO4J_*` variables and its `depends_on` entries leave the compose template.
- The backup service no longer backs up or restores Neo4j. Restoring a backup taken earlier ignores its `neo4j.dump`.
- The Neo4j Python dependencies are removed.

The relation types on memory events and API DTOs stay. New memories carry no relations. Decoupling those types from mem0
and removing the graph views is bbvch-ai/aihub-core#1715.

## Consequences

- One less database to run, back up and patch, and no GPL-3.0 service in the stack.
- Memory API responses return empty relation lists, so the memory-store graph views show no data until #1715 removes
  them.
- Existing deployments keep their `<volume_root>/neo4j` directory after upgrading, because Docker Compose removes the
  orphaned container but not its bind mount. That directory holds LLM-extracted entities about people that memory
  deletion no longer reaches, so operators must delete it. Hosted environments do this through `aihub-playbook`.
- Reintroducing relationship memory would need a new decision. It would go on the shared vector substrate of #1716,
  not a separate graph database.
