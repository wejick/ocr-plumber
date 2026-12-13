import { stringify } from "lossless-json";

export function stringifyJson(value: unknown): string {
  const encoded = stringify(value);
  if (encoded === undefined) {
    throw new TypeError("value is not JSON serializable");
  }
  return encoded;
}

export function firstJsonValue(text: string): { first: string; rest: string } {
  let index = skipWhitespace(text, 0);
  if (index >= text.length) {
    return { first: "", rest: "" };
  }
  const start = index;
  const opening = text[index];
  if (opening === "[" || opening === "{") {
    const stack: string[] = [];
    let inString = false;
    let escaped = false;
    for (; index < text.length; index += 1) {
      const character = text[index];
      if (inString) {
        if (escaped) {
          escaped = false;
        } else if (character === "\\") {
          escaped = true;
        } else if (character === '"') {
          inString = false;
        }
        continue;
      }
      if (character === '"') {
        inString = true;
      } else if (character === "[" || character === "{") {
        stack.push(character);
      } else if (character === "]" || character === "}") {
        stack.pop();
        if (stack.length === 0) {
          index += 1;
          return { first: text.slice(start, index), rest: text.slice(index) };
        }
      }
    }
    return { first: text.slice(start), rest: "" };
  }
  if (opening === '"') {
    index += 1;
    let escaped = false;
    for (; index < text.length; index += 1) {
      const character = text[index];
      if (escaped) {
        escaped = false;
      } else if (character === "\\") {
        escaped = true;
      } else if (character === '"') {
        index += 1;
        return { first: text.slice(start, index), rest: text.slice(index) };
      }
    }
    return { first: text.slice(start), rest: "" };
  }
  while (index < text.length && !/[\s,[\]{}]/u.test(text[index] ?? "")) {
    index += 1;
  }
  return { first: text.slice(start, index), rest: text.slice(index) };
}

export function skipWhitespace(text: string, start: number): number {
  let index = start;
  while (index < text.length && /[\x20\x09\x0a\x0d]/u.test(text[index] ?? "")) {
    index += 1;
  }
  return index;
}

export function hasTrailingJson(rest: string): boolean {
  return skipWhitespace(rest, 0) < rest.length;
}
