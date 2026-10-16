/**
 * Spawn the Python bridge, one process per call.
 *
 * One process per call rather than a long-lived server on purpose: the calls
 * are a handful per session, so the ~100 ms of interpreter start-up is not on
 * any hot path, and there is no lifecycle to get wrong -- no zombie child when
 * a profile reloads, no half-read response when a session is torn down. A
 * cached connection is the obvious optimisation to make later, and only after
 * something measures that it matters.
 */

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { delimiter, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));

/** Candidate roots, most specific first. */
function candidateRoots(configured) {
  const roots = [];
  if (configured) roots.push(resolve(configured));
  // .../integrations/dsh-plugin/lib -> the checkout root
  roots.push(resolve(HERE, "..", "..", ".."));
  if (process.env.AGENTEVO_ROOT_CHECKOUT) {
    roots.push(resolve(process.env.AGENTEVO_ROOT_CHECKOUT));
  }
  return roots;
}

/** A checkout is usable when the package we need to import is in it. */
function isCheckout(root) {
  try {
    return existsSync(join(root, "src", "agentevo", "bridge.py"));
  } catch {
    return false;
  }
}

/** Candidate interpreters, in the order a Mac user is likely to have them. */
function candidatePythons(configured) {
  if (configured) return [configured];
  const fromEnv = process.env.AGENTEVO_PYTHON;
  const list = [];
  if (fromEnv) list.push(fromEnv);
  list.push("python3");
  // The project's own environment, when it exists, is the one that has the
  // dependencies installed; preferring it avoids "works in the tests, not here".
  const conda = process.env.HOME
    ? join(process.env.HOME, "anaconda3", "envs", "agentevo", "bin", "python")
    : "";
  if (conda && existsSync(conda)) list.unshift(conda);
  list.push("/opt/homebrew/anaconda3/envs/agentevo/bin/python");
  return list;
}

export class Bridge {
  constructor({ coreRoot = "", python = "", timeoutMs = 20000 } = {}) {
    this.coreRoot =
      candidateRoots(coreRoot).find(isCheckout) ??
      candidateRoots(coreRoot)[0] ??
      "";
    this.pythons = candidatePythons(python);
    this.timeoutMs = timeoutMs;
  }

  /** True when we can actually run; used to explain failures precisely. */
  get ready() {
    return Boolean(this.coreRoot) && isCheckout(this.coreRoot);
  }

  /** One request -> one response. Never throws; failures come back as {error}. */
  async call(op, payload = {}) {
    if (!this.ready) {
      return {
        error:
          "agentevo core not found. Set coreRoot to the checkout that contains src/agentevo/bridge.py.",
        lookedIn: candidateRoots(this.coreRoot),
      };
    }
    const request = JSON.stringify({ op, ...payload });
    let lastError = "";
    for (const python of this.pythons) {
      const result = await this.#run(python, request);
      if (result !== undefined) return result;
      lastError = `${python} is not runnable`;
    }
    return { error: `no usable python interpreter: ${lastError}` };
  }

  /** Returns the parsed response, or undefined to try the next interpreter. */
  #run(python, request) {
    return new Promise((resolvePromise) => {
      let child;
      try {
        child = spawn(python, ["-m", "agentevo.bridge"], {
          cwd: this.coreRoot,
          env: {
            ...process.env,
            PYTHONPATH: [join(this.coreRoot, "src"), process.env.PYTHONPATH]
              .filter(Boolean)
              .join(delimiter),
            PYTHONUNBUFFERED: "1",
          },
          stdio: ["pipe", "pipe", "pipe"],
        });
      } catch {
        resolvePromise(undefined);
        return;
      }

      let stdout = "";
      let stderr = "";
      let settled = false;
      const finish = (value) => {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          resolvePromise(value);
        }
      };
      const timer = setTimeout(() => {
        child.kill("SIGKILL");
        finish({ error: `agentevo bridge timed out after ${this.timeoutMs} ms` });
      }, this.timeoutMs);

      child.stdout.on("data", (chunk) => (stdout += chunk));
      child.stderr.on("data", (chunk) => (stderr += chunk));
      child.on("error", () => finish(undefined)); // interpreter missing
      child.on("close", (code) => {
        const text = stdout.trim();
        if (!text) {
          finish({
            error: `agentevo bridge produced no output (exit ${code})`,
            stderr: stderr.trim().slice(0, 500),
          });
          return;
        }
        try {
          finish(JSON.parse(text));
        } catch {
          finish({
            error: "agentevo bridge wrote something that is not JSON",
            stdout: text.slice(0, 500),
            stderr: stderr.trim().slice(0, 500),
          });
        }
      });

      child.stdin.on("error", () => {});
      child.stdin.end(request);
    });
  }

  dispose() {
    // Nothing is held open; present so `apply` can return a disposer.
  }
}
