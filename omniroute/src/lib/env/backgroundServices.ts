const TRUTHY_ENV_VALUES = new Set(["1", "true", "yes", "on"]);
const FALSY_ENV_VALUES = new Set(["0", "false", "no", "off"]);

function isHostedEnv(env: NodeJS.ProcessEnv): boolean {
  const explicit = env.OMNIROUTE_HOSTED;
  if (explicit !== undefined && explicit.trim() !== "") {
    const value = explicit.trim().toLowerCase();
    if (FALSY_ENV_VALUES.has(value)) return false;
    if (TRUTHY_ENV_VALUES.has(value)) return true;
  }
  return TRUTHY_ENV_VALUES.has(String(env.RENDER ?? "").trim().toLowerCase());
}

/**
 * Whether OMNIROUTE_DISABLE_BACKGROUND_SERVICES is on. One reader for the schedulers that gate on
 * this flag, so they agree on which spellings count as "on".
 *
 * Hosted NexusRoute runs on a small free instance, so background schedulers and
 * the boot-time catalog warmup are off by default there. Set
 * OMNIROUTE_DISABLE_BACKGROUND_SERVICES=false to turn them back on.
 */
export function isBackgroundServicesDisabled(env: NodeJS.ProcessEnv = process.env): boolean {
  const raw = env.OMNIROUTE_DISABLE_BACKGROUND_SERVICES;
  if (raw !== undefined && raw.trim() !== "") {
    return TRUTHY_ENV_VALUES.has(raw.trim().toLowerCase());
  }
  return isHostedEnv(env);
}
