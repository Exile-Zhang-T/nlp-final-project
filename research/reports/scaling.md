# Scaling report — the group chat as the team grows

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Same task set (12 tasks), deterministic mock model, only the team size varies.

| Teammates | Room messages | View an agent reads (chars) | Team-wide reading (chars) | Window | View saturated | Mean tool calls |
|---|---|---|---|---|---|---|
| 3 | 25 | 1699 (max 1699) | 5097 | 20 | yes | 1.33 |
| 5 | 25 | 1755 (max 1755) | 8775 | 20 | yes | 1.33 |
| 7 | 25 | 1795 (max 1795) | 12565 | 20 | yes | 1.33 |

## What this shows

Going from 3 to 7 teammates multiplied the
room traffic by 1.00x, but the
transcript an individual agent reads moved from 1699 to 1795 characters.

**The view does not grow with the team: it is capped by the
window.** Once the room holds more than 20
messages, every agent reads the most recent ones and nothing
earlier. So the usual fear -- 'broadcast drowns the context as
the team grows' -- is not what happens here.

The real cost is the other one: **context is dropped, not
bounded**. An agent that was offline for a while comes back to a
window that no longer contains what was decided while it was
away. A window makes the cost predictable and makes the loss
silent, which is a different failure rather than a smaller one.

This is the argument for a task board and a mailbox next to the
group chat: durable state and addressed messages survive the
window, and the broadcast becomes a notification layer.

**The cost that does scale is the aggregate.** Per agent the
transcript is capped, but every agent reads it, so the
team-wide reading cost went from 5097 to 12565 characters (2.47x) as the
roster grew. A broadcast is free per message and linear in
recipients, which is exactly why the topology question is
"who needs to know" rather than "how do we send it".
