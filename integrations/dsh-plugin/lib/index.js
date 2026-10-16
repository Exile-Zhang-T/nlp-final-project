/**
 * agentevo for DeepSeek Harness.
 *
 * dsh already ships an agent team: a Lead, named teammates, a durable mailbox
 * and a shared task board, with a UI. Two things it deliberately does not have
 * are the two this project spent its time on:
 *
 *   * per-teammate isolated workspaces. dsh's team shares one directory, and
 *     its own README says independent working directories are unsupported.
 *   * memory that survives a session. Every dsh conversation starts from
 *     nothing, so a team cannot get better at a task family over time.
 *
 * This plugin adds the second (and exposes the first through the same core).
 * It does not re-implement either in TypeScript: the logic lives in the Python
 * core, which has a test suite, and this is a thin adapter that registers tools
 * and shells out to it. One implementation rather than two that drift.
 *
 * ## Why there are no `@deepseek-ai/*` imports here
 *
 * A plugin installed by path is resolved from its own directory, so its imports
 * resolve from there too -- and the dsh packages are not there. The first
 * version imported `defineTool` and `schemastery`, loaded, and failed with
 * "failed to import" and no explanation:
 *
 *     dsh: warning: 1 entry did not activate
 *     agentevo-bridge (dsh-plugin-agentevo): failed to import
 *
 * The npm copies of those packages are a different version line from the
 * bundled runtime (0.0.1-rc.1 against 0.2.0-rc.2), so depending on the registry
 * would be a version mismatch rather than a fix. `defineTool` turns out to be a
 * builder for a plain object -- the registry only requires `name`, `output`
 * `{schema, render}` and `execute` -- so the honest answer is to construct that
 * object directly and depend on nothing. A plugin with no imports cannot fail
 * this way.
 */

import { Bridge } from "./bridge.js";

/** Cordis plugin name. */
export const name = "agentevo";

/** Services this plugin needs from the host. */
export const inject = ["tools", "systemPrompt"];

/**
 * Defaults for the loader config.
 *
 * Deliberately *not* exported as `Config`. Cordis validates a plugin's config
 * against `Config["~standard"]`, i.e. a schemastery schema, and a plain object
 * with the same shape fails deep inside the loader:
 *
 *     TypeError: Cannot read properties of undefined (reading 'validate')
 *
 * With no `Config` export, Cordis passes the config through untouched
 * (`if (!runtime.Config) return config`), which is exactly what this plugin
 * wants: every key is optional and has a default applied in `apply`.
 */
const DEFAULTS = {
  coreRoot: "",
  python: "",
  topK: 3,
  /** Inject recalled experience into the system prompt once a task is known. */
  autoRecall: true,
  /** Sort order of the injected section: just after the team policy (600). */
  sectionOrder: 650,
};

/** A JSON-schema output block, which is all `register` requires. */
function output(schema) {
  return {
    schema,
    render: (_args, value) => [{ type: "text", text: JSON.stringify(value) }],
  };
}

const ARRAY_OF_STRINGS = { type: "array", items: { type: "string" } };

/** Text of a message whose content is content-parts, tolerating extra parts. */
function textOf(message) {
  const content = message?.content;
  if (!Array.isArray(content)) return typeof content === "string" ? content : "";
  return content
    .filter((part) => part?.type === "text" && typeof part.text === "string")
    .map((part) => part.text)
    .join("\n");
}

/** Stable key for whatever the host hands us: a session, an agent, or a name. */
function keyOf(subject) {
  return String(subject?.id ?? subject?.sessionId ?? subject ?? "default");
}

/** Wrap a bridge call so a failure is a readable tool result, not a crash. */
async function callTool(bridge, op, payload) {
  const result = await bridge.call(op, payload);
  if (result && typeof result === "object" && "error" in result) {
    return { ok: false, ...result };
  }
  return { ok: true, ...result };
}

/** Apply the plugin to one host context. */
export function apply(ctx, config = {}) {
  const settings = { ...DEFAULTS, ...(config ?? {}) };
  const bridge = new Bridge({
    coreRoot: settings.coreRoot ?? "",
    python: settings.python ?? "",
  });
  const topK = Number(settings.topK) > 0 ? Number(settings.topK) : DEFAULTS.topK;
  const order = Number.isFinite(Number(settings.sectionOrder))
    ? Number(settings.sectionOrder)
    : DEFAULTS.sectionOrder;

  // Automatic recall.
  //
  // The first user message of a session is treated as "the task", and the
  // experience relevant to it is fetched in the background and injected as
  // prompt text. Three deliberate limits:
  //
  //   * Prompt *sections* rather than an injected model message. A section is
  //     plain text; a message has to be a valid session object with an id and a
  //     source tag, and building one wrong corrupts the log rather than the
  //     prompt.
  //   * The fetch is asynchronous, so the injection lands from the next step
  //     rather than the first. A synchronous hook cannot await a subprocess,
  //     and blocking the assembly would be worse than being one step late.
  //   * Only the first user message primes it. Later messages are follow-ups,
  //     and re-recalling per message would spend context on the same answer.
  const primed = new Set();
  const recalledText = new Map();
  // What was offered, so the outcome of the attempt can be credited back to it.
  // Offering is not evidence; finishing is.
  const recalledIds = new Map();
  if (settings.autoRecall) {
    ctx.on("session/event", (subject, event) => {
      if (process.env.AGENTEVO_DEBUG) {
        console.error(`[agentevo] event=${event?.type} key=${keyOf(subject)}`);
      }
      if (event?.type !== "user/message") return;
      const key = keyOf(subject);
      if (primed.has(key)) return;
      const task = textOf(event.data);
      if (!task.trim()) return;
      primed.add(key);
      if (process.env.AGENTEVO_DEBUG) {
        console.error(
          `[agentevo] priming key=${key} root=${bridge.coreRoot} ready=${bridge.ready} task=${JSON.stringify(task.slice(0, 60))}`,
        );
      }
      bridge
        .call("recall", { family: "", query: task, agent: "", k: topK })
        .then((result) => {
          if (process.env.AGENTEVO_DEBUG) {
            console.error(
              `[agentevo] recall done for ${key}: ${JSON.stringify(result).slice(0, 240)}`,
            );
          }
          if (result?.rendered) {
            recalledText.set(key, result.rendered);
            recalledIds.set(
              key,
              (result.recalled ?? []).map((item) => ({
                id: item.id,
                kind: item.kind,
                store: item.store,
              })),
            );
          }
        })
        .catch((error) => {
          if (process.env.AGENTEVO_DEBUG) {
            console.error(`[agentevo] recall threw for ${key}: ${error}`);
          }
        });
    });

    ctx.systemPrompt.variable("agentevo_memory", (context) => {
      const subject = context?.agent?.session ?? context?.agent ?? context?.scope;
      if (process.env.AGENTEVO_DEBUG) {
        console.error(
          `[agentevo] assemble key=${keyOf(subject)} cached=${[...recalledText.keys()].join(",")}`,
        );
      }
      return recalledText.get(keyOf(subject)) ?? "";
    });
    ctx.systemPrompt.section({
      name: "agentevo:experience",
      order,
      text: "{{agentevo_memory}}",
    });

    // The automatic injection above lands from the second step, because the
    // first prompt is assembled before the task text exists and a subprocess
    // cannot be awaited from a synchronous hook. A single-step task therefore
    // sees nothing automatically, so the policy below tells the model to ask --
    // and to leave something behind for the next session.
    ctx.systemPrompt.section({
      name: "agentevo:policy",
      order: order - 1,
      text:
        "This deployment has persistent experience across sessions. Before " +
        "starting a piece of work you have not done before, call " +
        "`agentevo_recall` with a short family name and the task description; " +
        "when you finish something, call `agentevo_record` with how it went, " +
        "and call `agentevo_distill` once a family has been attempted a few " +
        "times. If a specific recalled item turned out to be wrong, call " +
        "`agentevo_feedback` with its id and `success: false` -- that is the " +
        "only way bad advice ever gets retired. Experience that is relevant may " +
        "also appear above under 'Relevant experience from past tasks'; prefer " +
        "it over guessing, but say so if it contradicts what you observe.",
    });
  }

  ctx.tools.register({
    name: "agentevo_recall",
    description:
      "Recall experience this team has accumulated for a task family. Returns " +
      "distilled lessons and skills, best first, with how often each has " +
      "actually worked. An empty list means the team has never solved anything " +
      "like this before, which is an answer rather than a failure.",
    parameters: {
      type: "object",
      additionalProperties: false,
      properties: {
        family: {
          type: "string",
          description: "Task family, e.g. 'code_writing' or 'literature_review'.",
        },
        query: {
          type: "string",
          description: "What the task is about; drives similarity ranking.",
        },
        agent: {
          type: "string",
          description: "Whose memory to search. Defaults to the shared store.",
        },
      },
      required: ["family"],
    },
    output: output({
      type: "object",
      properties: {
        ok: { type: "boolean" },
        recalled: {
          type: "array",
          items: {
            type: "object",
            properties: {
              id: { type: "string" },
              kind: { type: "string" },
              text: { type: "string" },
              weight: { type: "number" },
              score: { type: "number" },
            },
          },
        },
        rendered: { type: "string" },
      },
    }),
    async execute(args) {
      return callTool(bridge, "recall", {
        family: args.family,
        query: args.query ?? args.family,
        agent: args.agent ?? "",
        k: topK,
      });
    },
  });

  ctx.tools.register({
    name: "agentevo_record",
    description:
      "Record how one task attempt went so the team can learn from it. Call " +
      "this when a delegated piece of work finishes, however it finished.",
    parameters: {
      type: "object",
      additionalProperties: false,
      properties: {
        family: { type: "string", description: "Task family." },
        task: {
          type: "string",
          description: "Short task identifier or description.",
        },
        outcome: {
          type: "string",
          enum: ["success", "partial", "failure"],
          description: "How it went.",
        },
        agent: {
          type: "string",
          description: "Which teammate did the work. Defaults to the shared store.",
        },
        detail: {
          type: "string",
          description: "What happened, in one or two sentences.",
        },
        tools: {
          ...ARRAY_OF_STRINGS,
          description: "Tool names used, in order.",
        },
      },
      required: ["family", "task", "outcome"],
    },
    output: output({
      type: "object",
      properties: {
        ok: { type: "boolean" },
        episode_id: { type: "string" },
      },
    }),
    async execute(args, exec) {
      const key = keyOf(exec?.agent?.session ?? exec?.agent);
      return callTool(bridge, "record", {
        family: args.family,
        task: args.task,
        outcome: args.outcome,
        agent: args.agent ?? "",
        detail: args.detail ?? "",
        tools: args.tools ?? [],
        // Whatever this session was offered gets credited with this outcome.
        // Without it, usage never accumulates from the dsh side and the
        // pruning rule has nothing to act on.
        credit: recalledIds.get(key) ?? [],
      });
    },
  });

  ctx.tools.register({
    name: "agentevo_feedback",
    description:
      "Report whether one specific piece of recalled experience turned out to " +
      "be right. Use it when you can tell -- it is the only signal the team " +
      "has for retiring advice that does not work.",
    parameters: {
      type: "object",
      additionalProperties: false,
      properties: {
        id: {
          type: "string",
          description: "The lesson/skill id from a previous agentevo_recall.",
        },
        kind: {
          type: "string",
          enum: ["lesson", "skill"],
          description: "Which kind of entry it was.",
        },
        success: {
          type: "boolean",
          description: "True if following it helped, false if it misled you.",
        },
        store: {
          type: "string",
          description: "The store it came from, as recall reported it.",
        },
        agent: { type: "string", description: "Whose memory to credit." },
      },
      required: ["id", "success"],
    },
    output: output({
      type: "object",
      properties: {
        ok: { type: "boolean" },
        credited: { type: "number" },
        uncredited: { type: "array" },
      },
    }),
    async execute(args) {
      return callTool(bridge, "feedback", {
        id: args.id,
        kind: args.kind ?? "lesson",
        success: args.success,
        store: args.store ?? "own",
        agent: args.agent ?? "",
      });
    },
  });

  ctx.tools.register({
    name: "agentevo_distill",
    description:
      "Turn a task family's recent attempts into reusable lessons and skills. " +
      "Worth calling after a family has been attempted a few times; it refuses " +
      "when there is not enough evidence yet and says why.",
    parameters: {
      type: "object",
      additionalProperties: false,
      properties: {
        family: { type: "string", description: "Task family to distil." },
        agent: {
          type: "string",
          description: "Whose episodes to distil. Defaults to the shared store.",
        },
      },
      required: ["family"],
    },
    output: output({
      type: "object",
      properties: {
        ok: { type: "boolean" },
        created: { type: "array" },
        episodes: { type: "number" },
        successes: { type: "number" },
        skipped: { type: "string" },
      },
    }),
    async execute(args) {
      return callTool(bridge, "distill", {
        family: args.family,
        agent: args.agent ?? "",
      });
    },
  });

  ctx.tools.register({
    name: "agentevo_stats",
    description:
      "What the team has learned so far: episodes recorded, lessons live, " +
      "lessons retired, and skills written.",
    parameters: {
      type: "object",
      additionalProperties: false,
      properties: {
        agent: { type: "string", description: "Limit to one teammate." },
      },
    },
    output: output({
      type: "object",
      properties: {
        ok: { type: "boolean" },
        agents: { type: "array" },
        root: { type: "string" },
      },
    }),
    async execute(args) {
      return callTool(bridge, "stats", { agent: args.agent ?? "" });
    },
  });

  return () => bridge.dispose();
}
