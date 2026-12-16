import ProviderDetailPageClient from "./ProviderDetailPageClient";
import { isHostedRuntime } from "@omniroute/open-sse/config/localOnlyNoAuthProviders.ts";

// Thin route wrapper — all logic lives in ProviderDetailPageClient (Issue #3501,
// Phase 0 of the strangler-fig decomposition of this 12.8K-LOC god-component).
// The client reads the route id itself via useParams(), so only the server-side
// hosted flag is threaded through (local-only providers get a locked view).
export default function ProviderDetailPage() {
  return <ProviderDetailPageClient initialHostedMode={isHostedRuntime()} />;
}
