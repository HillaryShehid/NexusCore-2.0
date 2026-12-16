import { NextResponse } from "next/server";
import { requireManagementAuth } from "@/lib/api/requireManagementAuth";
import { getProviderConnections } from "@/lib/db/providers";
import { getProviderNodes } from "@/lib/db/providers/nodes";
import { getCombos } from "@/lib/db/combos";
import { NOAUTH_PROVIDERS } from "@/shared/constants/providers/noauth";

export const dynamic = "force-dynamic";

type AnyRecord = Record<string, unknown>;

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function baseUrlOf(connection: AnyRecord): string {
  const direct = text(connection.baseUrl) || text(connection.base_url);
  if (direct) return direct;
  const specific = connection.providerSpecificData;
  if (specific && typeof specific === "object") {
    const record = specific as AnyRecord;
    return text(record.baseUrl) || text(record.base_url);
  }
  return "";
}

function modelsOf(connection: AnyRecord): string[] {
  const specific = connection.providerSpecificData;
  const raw =
    (Array.isArray(connection.models) && connection.models) ||
    (specific && typeof specific === "object"
      ? (specific as AnyRecord).models
      : undefined);
  if (!Array.isArray(raw)) return [];
  return raw.map((item) => text(item)).filter(Boolean);
}

/**
 * Service-to-service export used by the NexusCore backend to pull the owner's
 * NexusRoute providers, keys, nodes and combos into the Nexus pool. One-way:
 * NexusRoute never receives Nexus keys from this route.
 */
export async function GET(request: Request) {
  const authError = await requireManagementAuth(request);
  if (authError) return authError;

  try {
    const [connections, nodes, combos] = await Promise.all([
      getProviderConnections({}, 500),
      getProviderNodes(),
      getCombos(500),
    ]);

    const noauth = Object.values(NOAUTH_PROVIDERS)
      .filter((provider) => {
        const record = provider as unknown as AnyRecord;
        return !record.localOnly && !record.isLocalCli;
      })
      .map((provider) => {
        const record = provider as unknown as AnyRecord;
        return {
          id: text(record.id),
          alias: text(record.alias),
          name: text(record.name) || text(record.id),
          website: text(record.website),
          baseUrl: text(record.baseUrl) || text(record.base_url),
          freeNote: text(record.freeNote),
          authHint: text(record.authHint),
          serviceKinds: Array.isArray(record.serviceKinds) ? record.serviceKinds : [],
          browserBacked: Boolean(record.browserBacked),
        };
      })
      .filter((provider) => provider.id);

    return NextResponse.json({
      connections: connections.map((connection) => {
        const record = connection as unknown as AnyRecord;
        return {
          id: text(record.id),
          provider: text(record.provider),
          name: text(record.name) || text(record.provider),
          apiKey: text(record.apiKey) || text(record.api_key),
          baseUrl: baseUrlOf(record),
          models: modelsOf(record),
          isActive: record.isActive !== false,
        };
      }),
      nodes: nodes.map((node) => {
        const record = node as unknown as AnyRecord;
        return {
          id: text(record.id),
          prefix: text(record.prefix),
          name: text(record.name),
          type: text(record.type),
          baseUrl: text(record.baseUrl) || text(record.base_url),
        };
      }),
      combos: combos.map((combo) => {
        const record = combo as unknown as AnyRecord;
        return {
          id: text(record.id),
          name: text(record.name),
          models: Array.isArray(record.models) ? record.models : [],
          strategy: text(record.strategy),
        };
      }),
      noauth,
    });
  } catch {
    return NextResponse.json(
      { error: "Could not export NexusRoute providers." },
      { status: 500 }
    );
  }
}
