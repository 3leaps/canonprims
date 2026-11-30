// SPDX-License-Identifier: MIT OR Apache-2.0
// A static file server for the browser gate (Node standard library only). It
// serves one directory under two path prefixes, each with its own
// Content-Security-Policy header, on 127.0.0.1 and an ephemeral port, and
// prints "port <n>" on stdout once it is listening.
//
//   /strict/  default-src 'none'; script-src 'self'
//   /wasm/    default-src 'none'; script-src 'self' 'wasm-unsafe-eval'
//
// Usage: node server.mjs <root>

import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize, resolve, sep } from "node:path";

export const POLICIES = {
  strict: "default-src 'none'; script-src 'self'",
  wasm: "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'",
};

const TYPES = { ".html": "text/html; charset=utf-8", ".mjs": "text/javascript", ".js": "text/javascript" };

const root = resolve(process.argv[2] ?? ".");

const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://localhost");
  const match = /^\/(strict|wasm)\/(.*)$/.exec(url.pathname);
  const rel = match ? normalize(match[2] === "" ? "index.html" : match[2]) : null;
  const file = rel === null ? null : join(root, rel);
  if (!match || rel.startsWith("..") || !file.startsWith(root + sep) || !(extname(file) in TYPES)) {
    res.writeHead(404, { "Content-Type": "text/plain" });
    res.end("not found\n");
    return;
  }
  try {
    const body = await readFile(file);
    res.writeHead(200, {
      "Content-Type": TYPES[extname(file)],
      "Content-Security-Policy": POLICIES[match[1]],
      "Cache-Control": "no-store",
    });
    res.end(body);
  } catch {
    res.writeHead(404, { "Content-Type": "text/plain" });
    res.end("not found\n");
  }
});

server.listen(0, "127.0.0.1", () => {
  process.stdout.write(`port ${server.address().port}\n`);
});
