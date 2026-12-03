// Builds the OpenCut editor (a static Next.js export) and installs the result
// into frontend/public/editor, so the LocalShorts frontend serves the editor
// itself at /editor. Run with `npm run build:editor` after changing editor code.
import { cpSync, existsSync, rmSync } from "node:fs";
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const app = path.join(root, "editor", "apps", "embed");
const out = path.join(app, "out");
const dest = path.join(root, "public", "editor");

// The editor is a bun workspace; fall back to npx if bun isn't installed.
const hasBun =
  spawnSync("bun", ["--version"], { stdio: "ignore", shell: true }).status === 0;
const command = hasBun ? "bun run build" : "npx next build";

console.log(`Building editor with ${command}...`);
const build = spawnSync(command, { cwd: app, stdio: "inherit", shell: true });

if (build.status !== 0) {
  console.error("Editor build failed.");
  process.exit(build.status ?? 1);
}
if (!existsSync(path.join(out, "index.html"))) {
  console.error(`No static export at ${out}. Check apps/embed/next.config.ts.`);
  process.exit(1);
}

rmSync(dest, { recursive: true, force: true });
cpSync(out, dest, { recursive: true });
console.log(`Editor installed at ${path.relative(root, dest)}`);
