export type MarkName = "fold" | "sails" | "arch" | "pulse" | "bloom" | "compass" | "sprout" | "orbit" | "weave";
export const marks: Readonly<Record<MarkName, string>>;
export function markSvg(mark: MarkName): string;
