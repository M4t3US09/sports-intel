// Static export fix-up: Next writes route prefetch files as  nba/__next.nba/__PAGE__.txt
// but the browser requests  nba/__next.nba.__PAGE__.txt . Static hosts (GitHub Pages) don't rewrite,
// so also write each file under the flattened name. Usage: node scripts/flatten-segments.mjs out
import { copyFileSync, readdirSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";

const root = process.argv[2] || "out";
let n = 0;

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (!statSync(p).isDirectory()) continue;
    if (name === "_next" || name === "data") continue;
    if (name.startsWith("__next.")) flatten(p, dir);
    else walk(p);
  }
}

function flatten(segDir, parent) {
  const files = [];
  const collect = (d) => readdirSync(d).forEach((f) => (statSync(join(d, f)).isDirectory() ? collect(join(d, f)) : files.push(join(d, f))));
  collect(segDir);
  for (const f of files) {
    const flat = relative(parent, f).split(sep).join(".");
    copyFileSync(f, join(parent, flat));
    n++;
  }
}

walk(root);
console.log(`flatten-segments: wrote ${n} files`);
