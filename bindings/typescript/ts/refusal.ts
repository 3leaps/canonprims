// SPDX-License-Identifier: MIT OR Apache-2.0

/**
 * Every refusal code, in spec order. `not_canonical` comes only from check and
 * the helpers that require canonical input; `duplicate_set_element` and
 * `not_an_array` only from the canonical-set helpers.
 */
export const CODES = [
  "too_large",
  "invalid_utf8",
  "invalid_json",
  "lone_surrogate",
  "noncharacter",
  "duplicate_member",
  "non_finite_number",
  "integer_outside_binary64",
  "too_deep",
  "not_canonical",
  "duplicate_set_element",
  "not_an_array",
] as const;

export type Code = (typeof CODES)[number];

/** The input has no canonical form (or, from {@link check}, is not in it). */
export class Refusal extends Error {
  /** Normative, identical across languages. */
  readonly code: Code;
  /** Informative byte offset in the input where the defect was found. */
  readonly offset: number;

  constructor(code: Code, offset: number) {
    super(`${code} at byte ${offset}`);
    this.name = "Refusal";
    this.code = code;
    this.offset = offset;
  }
}
