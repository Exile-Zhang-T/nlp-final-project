# Mutation report

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Each row is a deliberate defect injected into a private copy of the
source tree. A row that is *killed* is a behaviour the suite defends;
a row that *survives* is a behaviour nothing checks.

- Mutations: 4
- Killed: 1
- Survived: 3
- Unusable anchors: 0

Mutation score: **25.0%**.

| Mutation | Target | Result | What a survivor would mean |
|---|---|---|---|
| `tuning-top-k` | `src/agentevo/memory.py` | ❌ **survived** | retrieval offers fewer items than the documented default |
| `tuning-prune-min-uses` | `src/agentevo/memory.py` | ❌ **survived** | bad advice is effectively never retired |
| `tuning-retrieval-weight-floor` | `src/agentevo/memory.py` | ❌ **survived** | deprecated-by-weight lessons are still offered to the model |
| `tuning-distillation-trigger` | `src/agentevo/evolution.py` | ✅ killed | distillation waits so long it never runs, so nothing is ever learned |

## Survivors — these are the holes

**`tuning-top-k`** survived. retrieval offers fewer items than the documented default.

```diff
--- src/agentevo/memory.py
- DEFAULT_TOP_K = 3
+ DEFAULT_TOP_K = 2
```

No test failed, so nothing in the suite depends on this behaviour. Either add a test or record why it does not matter.

**`tuning-prune-min-uses`** survived. bad advice is effectively never retired.

```diff
--- src/agentevo/memory.py
- MIN_USES_FOR_PRUNE = 5
+ MIN_USES_FOR_PRUNE = 500
```

No test failed, so nothing in the suite depends on this behaviour. Either add a test or record why it does not matter.

**`tuning-retrieval-weight-floor`** survived. deprecated-by-weight lessons are still offered to the model.

```diff
--- src/agentevo/memory.py
- MIN_RETRIEVAL_WEIGHT = 0.4
+ MIN_RETRIEVAL_WEIGHT = 0.0
```

No test failed, so nothing in the suite depends on this behaviour. Either add a test or record why it does not matter.
