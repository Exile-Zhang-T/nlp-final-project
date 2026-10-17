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
 * The dsh runtime this plugin was last verified against.
 *
 * dsh is a release candidate: the surfaces below can change between builds,
 * and when they do the first symptom is the one this file's header describes --
 * `1 entry did not activate` with no explanation. Recording the version turns
 * "it broke" into "it broke after an upgrade from the version that was
 * tested", which is a diagnosis rather than a guess.
 *
 * **What "verified" means here, precisely**, because it is easy to overclaim:
 * the plugin mounts in this host without an activation warning, `probeHost`
 * finds all four surfaces, and `test/activate.mjs` passes all twenty checks
 * against a stand-in host that implements this contract. It does **not** mean a
 * live model call was made on this version -- that needs an API key, and the
 * drift test does not have one. The last live call was on 0.2.0-rc.2.
 *
 * `0.2.1-rc.2` was recorded on 2026-10-18, the day the version-drift test first
 * fired by itself: the host had auto-updated underneath a green tree, which is
 * exactly the event this constant exists to make visible.
 */
export const VERIFIED_DSH = "0.2.1-rc.2";

/**
 * Every host surface this plugin touches, in one list.
 *
 * Not documentation: `apply` probes each entry before using it, and the test
 * suite reads this list back out of the source and fails if the code touches
 * anything that is not on it. The failure mode being prevented is silent --
 * a plugin that reaches into one extra `ctx.something` works until the build
 * that removes it, and then fails with no message that names the thing.
 *
 * Each entry is `[path, label]`, where `path` is resolved against the host
 * context and `label` is what the diagnostic tells the operator to look for.
 */
export const HOST_API = [
  ["on", "session events (session/event)"],
  ["tools.register", "the tool registry"],
  ["systemPrompt.variable", "prompt variables"],
  ["systemPrompt.section", "prompt sections"],
];

/**
 * Resolve a dotted path against an object, without throwing.
 *
 * The try/catch is not decoration. A host context is a dependency-injection
 * container, and services there can be implemented as getters that throw when
 * they are not ready or were replaced. `probeHost`'s whole job is to report
 * what is missing rather than take the session down, so a probe that throws
 * would defeat the thing it exists for -- and it would throw from inside
 * `apply`, which is the "1 entry did not activate" failure this file opens by
 * describing.
 */
function resolvePath(root, path) {
  try {
    let node = root;
    for (const part of path.split(".")) {
      if (node == null) return undefined;
      node = node[part];
    }
    return node;
  } catch {
    return undefined;
  }
}

/**
 * Which of the host surfaces above are actually present.
 *
 * Returns `{ ok, missing: [{ path, label }] }`. Never throws: a probe that
 * throws is a probe that cannot report what it found.
 */
export function probeHost(ctx) {
  const missing = [];
  for (const [path, label] of HOST_API) {
    const value = resolvePath(ctx, path);
    if (path === "on" || path.endsWith(".register") || path.endsWith(".variable") || path.endsWith(".section")) {
      if (typeof value !== "function") missing.push({ path, label });
    } else if (value === undefined) {
      missing.push({ path, label });
    }
  }
  return { ok: missing.length === 0, missing };
}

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

  // Probe before touching anything. dsh is a release candidate, and the
  // failure this prevents is the worst kind: a host API that moved, a plugin
  // that half-registers, and a message that names neither the API nor the
  // consequence. Every branch below is guarded, so a partial host yields a
  // partial plugin *plus* a sentence explaining which part is missing.
  const compat = probeHost(ctx);
  const eventsAvailable = typeof resolvePath(ctx, "on") === "function";
  const toolsAvailable = typeof resolvePath(ctx, "tools.register") === "function";
  const promptAvailable =
    typeof resolvePath(ctx, "systemPrompt.variable") === "function" &&
    typeof resolvePath(ctx, "systemPrompt.section") === "function";

  if (!compat.ok) {
    // Deliberately not gated on AGENTEVO_DEBUG: a degraded plugin has to say
    // so without being asked, or the symptom is "the experience section is
    // missing" and the cause is invisible.
    const missing = compat.missing.map((item) => `${item.path} (${item.label})`);
    console.warn(
      `[agentevo] this dsh build does not look like ${VERIFIED_DSH}: missing ${missing.join(", ")}. ` +
        `Running with tools=${toolsAvailable ? "on" : "off"}, ` +
        `prompt-injection=${promptAvailable ? "on" : "off"}. ` +
        "The same tools are also available over MCP, which does not depend on these host APIs.",
    );
  }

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
  if (settings.autoRecall && eventsAvailable) {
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
  }

  if (settings.autoRecall && promptAvailable) {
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

  if (!toolsAvailable) {
    // Nothing to register into. The prompt sections above are the whole
    // plugin on such a host; the recall tools remain reachable over MCP.
    return () => bridge.dispose();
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
