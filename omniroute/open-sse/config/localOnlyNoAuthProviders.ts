/**
 * No-auth providers that only work on a local NexusRoute install.
 *
 * Each of these providers drives a CLI program or reads a local sign-in
 * profile on the machine running NexusRoute. A hosted container has no such
 * program or account, so on hosted deployments they stay disabled, out of
 * the model catalog, out of batch tests, and out of health/error summaries.
 * Local installs are unaffected.
 */

export interface LocalOnlyNoAuthProvider {
  id: string;
  alias: string;
  name: string;
}

export const LOCAL_ONLY_NOAUTH_PROVIDERS: readonly LocalOnlyNoAuthProvider[] = [
  { id: "auggie", alias: "aug", name: "Augment (Auggie CLI)" },
  { id: "devin-cli-agentic", alias: "dva", name: "Devin CLI Agentic Bridge" },
  { id: "zcode", alias: "zc", name: "ZCode (GLM Coding Plan)" },
  { id: "minimax-code", alias: "mmcode", name: "MiniMax Code" },
  { id: "codex-app-server", alias: "cxa", name: "OpenAI Codex (App-Server)" },
] as const;

export const LOCAL_ONLY_NOAUTH_PROVIDER_IDS: readonly string[] =
  LOCAL_ONLY_NOAUTH_PROVIDERS.map((p) => p.id);

const LOCAL_ONLY_BY_KEY = new Map<string, LocalOnlyNoAuthProvider>();
for (const provider of LOCAL_ONLY_NOAUTH_PROVIDERS) {
  LOCAL_ONLY_BY_KEY.set(provider.id, provider);
  LOCAL_ONLY_BY_KEY.set(provider.alias, provider);
}

type EnvLike = Record<string, string | undefined>;

function runtimeEnv(): EnvLike {
  return typeof process !== "undefined" && process.env ? process.env : {};
}

function isOn(raw: string | undefined): boolean {
  return raw === "1" || raw === "true" || raw === "on" || raw === "yes";
}

function isOff(raw: string | undefined): boolean {
  return raw === "0" || raw === "false" || raw === "off" || raw === "no";
}

/**
 * True when this process runs as a hosted service (the NexusRoute Render
 * image sets OMNIROUTE_HOSTED=true). Render's own RENDER=true is also honored
 * so a deployment that inherits the image without extra env stays consistent.
 * An explicit OMNIROUTE_HOSTED=0/false always wins over RENDER.
 */
export function isHostedRuntime(env: EnvLike = runtimeEnv()): boolean {
  const explicit = env.OMNIROUTE_HOSTED;
  if (explicit !== undefined && explicit !== "") {
    if (isOff(explicit)) return false;
    return isOn(explicit);
  }
  return isOn(env.RENDER);
}

export function findLocalOnlyNoAuthProvider(key: string | null | undefined): LocalOnlyNoAuthProvider | null {
  if (!key) return null;
  return LOCAL_ONLY_BY_KEY.get(key) ?? null;
}

export function isLocalOnlyNoAuthProviderKey(key: string | null | undefined): boolean {
  return findLocalOnlyNoAuthProvider(key) !== null;
}

/** Hosted-only check: a local-only provider is forced off in hosted mode. */
export function isLocalOnlyDisabledOnHosted(
  key: string | null | undefined,
  env: EnvLike = runtimeEnv()
): boolean {
  return isLocalOnlyNoAuthProviderKey(key) && isHostedRuntime(env);
}

export function localOnlyProviderName(key: string | null | undefined): string {
  return findLocalOnlyNoAuthProvider(key)?.name || String(key || "This provider");
}

export function hostedLocalOnlyMessage(key: string | null | undefined): string {
  return `${localOnlyProviderName(key)} is local-only. It needs a CLI program and signed-in account on your own computer, so it is disabled on hosted NexusRoute. Add it in a local NexusRoute install instead.`;
}

/** Id and alias keys for every local-only provider (used to force-block them hosted). */
export function getLocalOnlyNoAuthProviderKeys(): string[] {
  return LOCAL_ONLY_NOAUTH_PROVIDERS.flatMap((p) => [p.id, p.alias]);
}

/** Id and alias keys that hosted mode forces into the blocked set (empty on local installs). */
export function getHostedLocalOnlyBlockedKeys(env: EnvLike = runtimeEnv()): string[] {
  return isHostedRuntime(env) ? getLocalOnlyNoAuthProviderKeys() : [];
}

export function getHostedRuntimeInfo(env: EnvLike = runtimeEnv()): {
  hosted: boolean;
  localOnlyProviderIds: string[];
} {
  return {
    hosted: isHostedRuntime(env),
    localOnlyProviderIds: [...LOCAL_ONLY_NOAUTH_PROVIDER_IDS],
  };
}
