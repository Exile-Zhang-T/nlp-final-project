/**
 * Activate the plugin against a stand-in host and report what it did.
 *
 * The browser plugin's real failure mode is silent: dsh says
 * `1 entry did not activate`, or says nothing at all, and the experience
 * section is simply missing from the prompt. There is no way to notice that by
 * reading the code, and no way to notice it from Python -- so this script
 * builds the smallest host that satisfies the plugin's declared contract,
 * calls `apply`, and prints exactly which surfaces it touched and what it
 * registered.
 *
 * It is run by `tests/test_dsh_plugin.py`, which asserts on the JSON below.
 * Skipped there if node is not installed; there is no Python-side substitute
 * for executing the JavaScript that actually ships.
 *
 * Usage: node integrations/dsh-plugin/test/activate.mjs [--json]
 */

import { apply, HOST_API, VERIFIED_DSH, inject, name, probeHost } from "../lib/index.js";

function makeHost({ tools = true, prompt = true, events = true } = {}) {
  const seen = { tools: [], sections: [], variables: [], events: [] };
  const ctx = {};
  if (tools) ctx.tools = { register: (tool) => seen.tools.push(tool) };
  if (events) ctx.on = (event, handler) => seen.events.push({ event, handler });
  if (prompt) {
    ctx.systemPrompt = {
      variable: (variable, resolve) => seen.variables.push({ variable, resolve }),
      section: (section) => seen.sections.push(section),
    };
  }
  return { ctx, seen };
}

const results = [];
function check(label, condition, detail = "") {
  results.push({ label, ok: Boolean(condition), detail });
}

// --- the healthy path -----------------------------------------------------
{
  const { ctx, seen } = makeHost();
  const probe = probeHost(ctx);
  check("a full host passes the probe", probe.ok, JSON.stringify(probe.missing));

  const disposer = apply(ctx, {});
  const names = seen.tools.map((tool) => tool.name).sort();
  check(
    "every advertised tool is registered",
    names.join(",") ===
      "agentevo_distill,agentevo_feedback,agentevo_recall,agentevo_record,agentevo_stats",
    names.join(","),
  );

  // The registry requires name + output.{schema,render} + execute. A tool
  // missing one of them is the failure the header of index.js describes.
  const malformed = seen.tools.filter(
    (tool) =>
      typeof tool.name !== "string" ||
      typeof tool.execute !== "function" ||
      typeof tool.output?.schema !== "object" ||
      typeof tool.output?.render !== "function",
  );
  check(
    "each tool has the shape the registry requires",
    malformed.length === 0,
    malformed.map((tool) => tool.name).join(","),
  );

  check("the prompt variable is declared", seen.variables.length === 1);
  check("prompt sections are added", seen.sections.length === 2);
  check(
    "the section order leaves room for the team policy",
    seen.sections.every((section) => typeof section.order === "number"),
  );
  check("the session hook is attached once", seen.events.length === 1);
  check("apply returns a disposer", typeof disposer === "function");
  disposer();
}

// --- a host whose systemPrompt moved -------------------------------------
{
  const warn = console.warn;
  const warnings = [];
  console.warn = (line) => warnings.push(String(line));
  try {
    const { ctx, seen } = makeHost({ prompt: false });
    apply(ctx, {});
    check("tools still register when systemPrompt is gone", seen.tools.length === 5);
    check(
      "the degradation is announced without being asked for",
      warnings.length === 1 &&
        warnings[0].includes("systemPrompt.variable") &&
        warnings[0].includes("MCP"),
      warnings.join(" | "),
    );
  } finally {
    console.warn = warn;
  }
}

// --- a host with no tool registry at all ---------------------------------
{
  const warn = console.warn;
  console.warn = () => {};
  try {
    const { ctx, seen } = makeHost({ tools: false });
    const disposer = apply(ctx, {});
    check("no tools are registered into a missing registry", seen.tools.length === 0);
    check("prompt sections still go in", seen.sections.length === 2);
    check("apply still returns a disposer", typeof disposer === "function");
  } finally {
    console.warn = warn;
  }
}

// --- a host whose service getters throw -----------------------------------
{
  const warn = console.warn;
  const warnings = [];
  console.warn = (line) => warnings.push(String(line));
  try {
    // A dependency-injection container may implement a service as a getter
    // that throws when it is not ready. Probing must survive that: the point
    // of the probe is to report what is missing instead of taking the session
    // down, and an exception here would escape from `apply` -- the exact
    // failure mode this plugin's header documents.
    const ctx = {
      get tools() {
        throw new Error("service 'tools' is not available in this context");
      },
      get systemPrompt() {
        throw new Error("service 'systemPrompt' is not available");
      },
      on: () => {},
    };
    const disposer = apply(ctx, {});
    check("a throwing service getter does not abort apply", typeof disposer === "function");
    check(
      "a throwing getter is reported as missing",
      warnings.length === 1 &&
        warnings[0].includes("tools.register") &&
        warnings[0].includes("MCP"),
      warnings.join(" | "),
    );
  } finally {
    console.warn = warn;
  }
}

// --- the contract itself --------------------------------------------------
{
  check("a verified dsh version is recorded", /^\d+\.\d+\.\d+/.test(VERIFIED_DSH));
  check("the tool service is injected", inject.includes("tools"));
  check("the plugin has a name", name === "agentevo");
  check(
    "the declared host surface is not empty",
    Array.isArray(HOST_API) && HOST_API.length === 4,
  );
}

// --- a broken environment must be a tool result, not a crash --------------
{
  const { ctx, seen } = makeHost();
  // A configured interpreter is used *instead of* the discovered ones, so
  // this is the "the environment moved" case rather than "auto-detect found
  // the checkout anyway". A tool that throws here takes the session with it;
  // one that returns an error shows the model what went wrong.
  apply(ctx, { python: "/nonexistent/python-does-not-exist" });
  const recall = seen.tools.find((tool) => tool.name === "agentevo_recall");
  let outcome;
  try {
    outcome = await recall.execute({ family: "f", query: "q" });
  } catch (error) {
    outcome = { threw: String(error) };
  }
  check(
    "a missing interpreter comes back as an error result",
    outcome && outcome.ok === false && typeof outcome.error === "string",
    JSON.stringify(outcome).slice(0, 200),
  );
}

const failures = results.filter((entry) => !entry.ok);
if (process.argv.includes("--json")) {
  process.stdout.write(JSON.stringify({ results, failures: failures.length }, null, 2));
} else {
  for (const entry of results) {
    process.stdout.write(`${entry.ok ? "ok  " : "FAIL"} ${entry.label}${entry.detail ? ` -- ${entry.detail}` : ""}\n`);
  }
  process.stdout.write(`${results.length - failures.length}/${results.length} passed\n`);
}
process.exit(failures.length === 0 ? 0 : 1);
