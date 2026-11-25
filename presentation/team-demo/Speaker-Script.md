# AgentEvo | Single-presenter script

Five minutes on stage. One presenter throughout. The 30-second transition begins after 5:00. Bracketed text is a preparation cue. Start directly on slide 1.

## 0:00–1:20 | How agents and the framework interact

[Show the workbench briefly, then trace the arrows on the framework slide from top to bottom.]

We built AgentEvo around the way people use WeChat on a PC. Agents are contacts. Each project has a group chat, so the same engineer can work on two projects while their conversations and files stay separate.

The arrows show what crosses the boundary. First, the agents propose a task graph. The framework checks its dependencies, schedules the tasks that are ready, and tells each agent where to find its inputs. For example, a writer receives a link to the checked source notes.

If the writer needs to read that file, it requests a tool. The framework runs the tool and returns the text or an error. The writer decides what to do next and which draft to submit. The framework registers that revision, passes it to dependent tasks, and checks the assembled delivery.

## 1:20–2:00 | How agents turn experience into skills

After a task, the agent records what it tried and how it went. It compares similar attempts and merges recurring lessons. By default, a procedure needs at least two successes to qualify as a personal skill. When a similar task arrives, the agent can recall that procedure. The new outcome feeds back into the loop.

The team also maintains shared guides. Our web-app guide gives every engineer the same repeatable check: start the delivered app and send a real HTTP request.

## 2:00–3:00 | Mid-test results

Each row shows the fastest successful attempt we recorded for that task. The six results come from different rounds, and the times exclude network latency. All six tasks reached completion at least once. The investment plan had the shortest time at just over two minutes. The room usage dashboard took about six and a half minutes in its best run.

One detail matters when reading these numbers. A later campus news attempt took only 225 seconds, but it failed. The fastest attempt that actually delivered the news task took about 294 seconds. This chart shows the best completion time we observed for each task. To judge reliability, we would also count the failed and pending attempts.

## 3:00–4:00 | In-class test results

[Before presenting, replace the slide placeholders. Open the actual delivered file or the latest available artifact. Choose a short excerpt or screenshot that the audience can read. Use one of the following as speaking cues. Spend about 20 seconds showing the output and 20 seconds walking through the evidence.]

**If delivery is complete**

“The classroom task asked for [specific deliverable]. Here is the output our group produced. Look at [point to one visible feature or sentence]. This addresses the requirement to [requirement]. To check that, we [actual command, review or comparison]. The recorded result was [specific observed value or finding]. The final run status was [status]. From this example, we can confirm [narrow conclusion].”

**If the run is incomplete or a check fails**

“The classroom task asked for [specific deliverable]. By presentation time the group had produced [actual intermediate output, or latest completed step]. Here is what we can inspect. The outstanding requirement is [specific criterion]. The last recorded check shows [finding or pending state]. That leaves [specific effect on usability] unresolved. The run currently reports [status].”

## 4:00–5:00 | What it took to make an API do work

The biggest lesson for us was how much software sits between a model’s API response and an agent that can finish a job. A model can propose a command. Something still has to run it, capture what happened, and make the resulting file available to the next person.

One handoff that worked was tracking file revisions. A downstream member can see exactly what it received. One that broke was editorial repair. A reviewer identified a correction, but the published copy could still contain the original error. That taught us to check the final artifact itself. It also changed our understanding of skills. A useful skill gives another agent a procedure it can repeat and a way to tell whether it worked.

### Presenter references (offstage)

- Main snapshot used for the talk: [d21083c](https://github.com/Exile-Zhang-T/nlp-final-project/tree/d21083c3d2ba2b43c0c82c6acf7f74b83e2858c6).
- [Experience distillation](https://github.com/Exile-Zhang-T/nlp-final-project/blob/d21083c3d2ba2b43c0c82c6acf7f74b83e2858c6/src/agentevo/evolution.py) and [shared Python web-app skill](https://github.com/Exile-Zhang-T/nlp-final-project/tree/d21083c3d2ba2b43c0c82c6acf7f74b83e2858c6/skills/software/python-stdlib-web-app).
- [Team notes on artifact handoffs and the editorial repair failure](https://github.com/Exile-Zhang-T/nlp-final-project/blob/d21083c3d2ba2b43c0c82c6acf7f74b83e2858c6/presentation/AgentEvo_5min_Script.md).

