// SPDX-License-Identifier: MIT OR Apache-2.0
// The two runtime globals this package uses. Every target runtime (Node.js,
// Deno, Bun, browsers, edge isolates) provides them; declaring them here keeps
// the build free of DOM or Node type packages, so the emitted types assume
// neither.
declare class TextEncoder {
  encode(input: string): Uint8Array;
}
declare class TextDecoder {
  constructor(label: string, options: { fatal: boolean; ignoreBOM: boolean });
  decode(input: Uint8Array): string;
}
