#!/usr/bin/env node
// `npx celestrium`: a launcher for the Python package celestrium-deck (https://pypi.org/project/celestrium-deck/).
// It runs the pinned version through uv (`uvx`), or pipx if that is what you have. It downloads nothing itself and
// sends nothing anywhere; if neither tool is installed it prints how to get one and exits.
"use strict";

const { spawn, spawnSync } = require("node:child_process");
const pkg = require("../package.json");

const SPEC = process.env.CELESTRIUM_DECK_SPEC || `celestrium-deck==${pkg.pythonVersion}`;
const ARGS = process.argv.slice(2);

function has(cmd) {
  const r = spawnSync(cmd, ["--version"], { stdio: "ignore", shell: false });
  return r.status === 0;
}

function run(cmd, args) {
  const child = spawn(cmd, args, { stdio: "inherit", shell: false });
  // The terminal UI handles Ctrl+C itself; the launcher must not die first and leave the screen in raw mode.
  process.on("SIGINT", () => {});
  child.on("exit", (code, signal) => process.exit(signal ? 1 : code ?? 0));
  child.on("error", (e) => {
    console.error(`celestrium: could not start ${cmd}: ${e.message}`);
    process.exit(1);
  });
}

if (ARGS[0] === "--launcher-info") {
  console.log(JSON.stringify({ launcher: pkg.version, python_package: SPEC, uv: has("uvx"), pipx: has("pipx") }));
  process.exit(0);
}

if (has("uvx")) {
  run("uvx", ["--from", SPEC, "celestrium-deck", ...ARGS]);
} else if (has("pipx")) {
  run("pipx", ["run", "--spec", SPEC, "celestrium-deck", ...ARGS]);
} else {
  const win = process.platform === "win32";
  console.error(
    [
      "celestrium needs uv (or pipx) to run its Python engine. Install uv, then run `npx celestrium` again:",
      "",
      win
        ? '  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
        : "  curl -LsSf https://astral.sh/uv/install.sh | sh",
      "",
      "or, with Python 3.10+ already installed:  pip install celestrium-deck && celestrium-deck",
      "More: https://docs.astral.sh/uv/getting-started/installation/",
    ].join("\n"),
  );
  process.exit(1);
}
