#!/usr/bin/env node
// Regression guard for the desktop API-base bug: the page is served from
// tauri://localhost, so any absolute "/api..." request reaches the shell.
// api.js must derive every API root from BASE (which the shell injects), and no
// other module may fetch a literal "/api" path.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const SRC = new URL("../src", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const failures = [];

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path);
    else if (/\.(js|jsx|ts|tsx)$/.test(name)) check(path);
  }
}

function check(path) {
  const text = readFileSync(path, "utf8");
  const rel = relative(SRC, path).replaceAll("\\", "/");
  if (rel === "api.js") {
    if (!/const V1 = `\$\{BASE\}\/v1`/.test(text)) {
      failures.push("api.js: V1 must be derived from BASE");
    }
    if (!/const ENGINE_V1 = V1/.test(text)) {
      failures.push("api.js: ENGINE_V1 must be derived from V1/BASE");
    }
    return;
  }
  if (/fetch\(\s*[\x60'"]\/api/.test(text)) {
    failures.push(`${rel}: fetches a literal "/api" path; import BASE from api.js`);
  }
}

walk(SRC);
if (failures.length) {
  console.error("API base check failed:\n - " + failures.join("\n - "));
  process.exit(1);
}
console.log("API base check passed");
