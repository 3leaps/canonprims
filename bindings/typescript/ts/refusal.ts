// SPDX-License-Identifier: MIT OR Apache-2.0

/**
 * Every refusal code of the four verbs, in spec order. `not_canonical` comes
 * only from check and the helpers that require canonical input.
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
] as const;

/** The two refusal codes only the canonical-set helpers produce. */
export const SET_CODES = ["not_an_array", "duplicate_set_element"] as const;

export type Code = (typeof CODES)[number] | (typeof SET_CODES)[number];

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
