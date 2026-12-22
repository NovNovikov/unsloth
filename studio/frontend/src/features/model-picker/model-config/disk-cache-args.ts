/** The size cap shares the existing per-model llama-server argument storage. */
const MAX_FLAG = "--slot-save-max-mb";

export function diskCacheLimit(args: readonly string[] | null | undefined): number | null {
  let value: number | null = null;
  for (let i = 0; i < (args?.length ?? 0); i++) {
    if (args?.[i] === MAX_FLAG && i + 1 < args.length) {
      const raw = args[++i];
      value = /^\d+$/.test(raw) && Number.isSafeInteger(Number(raw)) ? Number(raw) : null;
    }
  }
  return value;
}

export function withDiskCacheLimit(args: readonly string[] | null | undefined, limit: number | null): string[] | null {
  const result: string[] = [];
  for (let i = 0; i < (args?.length ?? 0); i++) {
    const arg = args![i];
    if (arg === MAX_FLAG) {
      if (i + 1 < args!.length && !args![i + 1].startsWith("-")) i++;
    } else {
      result.push(arg);
    }
  }
  if (limit !== null) result.push(MAX_FLAG, String(limit));
  return result.length ? result : null;
}
