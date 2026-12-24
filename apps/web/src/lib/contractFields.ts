// Omit uses keyof T, which widens literal field names to string on open API objects.
// Remap declared fields directly so a local projection keeps its precise property types.
export type OmitApiFields<T, K extends keyof T> = {
  [P in keyof T as string extends P ? never : number extends P ? never : P extends K ? never : P]: T[P];
};
