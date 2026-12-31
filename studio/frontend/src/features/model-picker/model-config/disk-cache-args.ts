import { extraArgFlagName } from "./llama-extra-args.ts";

/** The size cap shares the existing per-model llama-server argument storage. */
const MAX_FLAG = "--slot-save-max-mb";
const AUTO_FLAG = "--slot-save-auto";
const DISABLED_FLAG = "--no-slot-save-auto";

export function diskCacheLimit(args: readonly string[] | null | undefined): number | null {
  let value: number | null = null;
  for (let i = 0; i < (args?.length ?? 0); i++) {
    if (args && extraArgFlagName(args[i]) === MAX_FLAG && !args[i].includes("=") && i + 1 < args.length) {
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
    if (extraArgFlagName(arg) === MAX_FLAG) {
      if (!arg.includes("=") && i + 1 < args!.length && extraArgFlagName(args![i + 1]) === null) i++;
    } else {
      result.push(arg);
    }
  }
  if (limit !== null) result.push(MAX_FLAG, String(limit));
  return result.length ? result : null;
}

export function diskCacheState(
  args: readonly string[] | null | undefined,
  supported: boolean,
  competingEnv: boolean,
): { enabled: boolean; blockedBy: string | null } {
  const competingArg = args?.map(extraArgFlagName).find(
    (arg) => arg === "--cache-disk" || arg === "-cdisk",
  );
  const blockedBy = competingArg ?? (competingEnv ? "LLAMA_ARG_CACHE_DISK" : null);
  const disabled = args?.some((arg) => extraArgFlagName(arg) === DISABLED_FLAG);
  return { enabled: supported && blockedBy === null && !disabled, blockedBy };
}

export function withDiskCacheEnabled(
  args: readonly string[] | null | undefined,
  enabled: boolean,
): string[] | null {
  const result = (args ?? []).filter((arg) => {
    const flag = extraArgFlagName(arg);
    return flag !== AUTO_FLAG && flag !== DISABLED_FLAG;
  });
  if (!enabled) result.push(DISABLED_FLAG);
  return result.length ? result : null;
}
