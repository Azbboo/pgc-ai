/** Some IMEs report only the legacy process-key code on the commit keystroke. */
export function composing(key: Pick<KeyboardEvent, "isComposing" | "keyCode">) {
  return key.isComposing || key.keyCode === 229;
}
