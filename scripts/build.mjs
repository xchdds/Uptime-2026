// Builds the deploy output in dist/:
// - the Node service entry (server.mjs) and the service declaration (service.mjs),
// - the Python app itself (app.py, templates/, static/), which Flask reads at run time,
// - the Python packages from requirements.txt, vendored from PyPI wheels into dist/vendor.
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, copyFile, cp, rm } from "node:fs/promises";
import { createWriteStream } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";

const root = fileURLToPath(new URL("..", import.meta.url));
const dist = path.join(root, "dist");
const vendor = path.join(dist, "vendor");
const wheelCache = path.join(root, "node_modules", ".cache", "pypi-wheels");

// requirements.txt, resolved and pinned. Every package except markupsafe
// ships a pure-Python wheel; for markupsafe the C speedup is optional and
// MarkupSafe falls back to its pure-Python escape on any ImportError.
const wheels = [
  ["flask", "3.1.3"],
  ["werkzeug", "3.1.9"],
  ["jinja2", "3.1.6"],
  ["markupsafe", "3.0.4"],
  ["itsdangerous", "2.2.0"],
  ["click", "8.5.1"],
  ["blinker", "1.9.0"],
  ["requests", "2.34.2"],
  ["charset-normalizer", "3.5.3"],
  ["idna", "3.21"],
  ["urllib3", "2.8.0"],
  ["certifi", "2026.11.20"],
  ["gunicorn", "27.0.1"],
];

function pickWheel(filenames) {
  const pure = filenames.find((f) =>
    /-none-any\.whl$/.test(f) && !/\.win/.test(f),
  );
  if (pure) return pure;
  const cp311 = filenames.find((f) =>
    /^markupsafe-.*cp311-cp311-manylinux.*x86_64\.whl$/.test(f),
  );
  if (cp311) return cp311;
  throw new Error(`No usable wheel found among: ${filenames.join(", ")}`);
}

async function download(url, dest) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Download failed (${res.status}): ${url}`);
  await pipeline(Readable.fromWeb(res.body), createWriteStream(dest));
}

await rm(dist, { recursive: true, force: true });
await mkdir(vendor, { recursive: true });
await mkdir(wheelCache, { recursive: true });

for (const [name, version] of wheels) {
  const meta = await fetch(`https://pypi.org/pypi/${name}/${version}/json`);
  if (!meta.ok) throw new Error(`PyPI lookup failed (${meta.status}) for ${name} ${version}`);
  const json = await meta.json();
  const filename = pickWheel(json.urls.map((u) => u.filename));
  const release = json.urls.find((u) => u.filename === filename);
  if (!release) throw new Error(`Release metadata missing for ${filename}`);

  const cached = path.join(wheelCache, filename);
  if (!existsSync(cached)) {
    console.log(`Fetching ${filename}`);
    await download(release.url, cached);
  }
  // Wheels are zip archives; CPython's stdlib can extract them without pip.
  const result = spawnSync("python3", ["-m", "zipfile", "-e", cached, vendor], {
    stdio: "inherit",
  });
  if (result.status !== 0) throw new Error(`Unpacking failed for ${filename}`);
}

await copyFile(path.join(root, "app.py"), path.join(dist, "app.py"));
await copyFile(path.join(root, "service.mjs"), path.join(dist, "service.mjs"));
await copyFile(path.join(root, "server.mjs"), path.join(dist, "server.mjs"));
await cp(path.join(root, "templates"), path.join(dist, "templates"), { recursive: true });
await cp(path.join(root, "static"), path.join(dist, "static"), { recursive: true });

console.log(`Built ${dist}`);
