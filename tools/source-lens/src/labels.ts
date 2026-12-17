/** Bound untrusted labels and remove credentials and queries from module URLs. */
export function boundedLabel(input: string): string {
  let value = input;
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(value)) {
    try {
      const url = new URL(value);
      value = `${url.protocol}//${url.host}${url.pathname}`;
    } catch {
      value = "[invalid-url]";
    }
  }
  return value.replace(/\p{Cc}/gu, "?").slice(0, 160);
}
