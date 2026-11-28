import type { Client } from '@/client/client';
import type { CreateClientConfig } from '@/client/client.gen';
import { getActiveBusinessId } from '@/lib/business';

export function getServerBackendUrl() {
    return process.env.BACKEND_URL || 'http://api:8000';
}

/**
 * Resolve the base URL the browser should use to reach the backend API.
 *
 * Precedence:
 *   1. NEXT_PUBLIC_BACKEND_URL — explicit build-time operator config, always wins.
 *   2. backendApiEndpoint — the URL the backend reports it is running on via /health
 *      (surfaced through AppConfigContext). This is the address the browser actually
 *      reaches the backend at; for a backend on a private IP it is that private IP.
 *      Unknown at module init, so createClientConfig seeds without it and
 *      AppConfigProvider upgrades the client once /health resolves.
 *   3. window.location.origin — same-origin public deployment.
 *
 * This is the browser→API order. It is intentionally NOT tunnel-aware: the
 * Cloudflare tunnel URL is only for externally-hosted consumers (telephony
 * webhooks, MCP, external API triggers) that cannot reach a private IP — see
 * resolveWebhookBaseUrl.
 */
export function resolveBrowserBackendUrl(backendApiEndpoint?: string | null): string {
    return (
        process.env.NEXT_PUBLIC_BACKEND_URL ||
        backendApiEndpoint ||
        (typeof window !== 'undefined' ? window.location.origin : '')
    );
}

export const createClientConfig: CreateClientConfig = (config) => {
    // Use different URLs for server-side vs client-side
    const isServer = typeof window === 'undefined';
    let baseUrl: string;

    if (isServer) {
        baseUrl = getServerBackendUrl();
    } else {
        // The backend-reported endpoint is not known yet at module init;
        // AppConfigProvider upgrades the client base URL once /health reports it
        // (when no explicit NEXT_PUBLIC_BACKEND_URL is configured).
        baseUrl = resolveBrowserBackendUrl();
    }

    return {
        ...config,
        baseUrl,
    };
};

let interceptorRegistered = false;

/**
 * Register a request interceptor that attaches a fresh access token
 * to every outgoing SDK request. Idempotent — safe for React strict mode.
 */
export function setupAuthInterceptor(
    apiClient: Client,
    getAccessToken: () => Promise<string>,
    onSessionExpired?: () => void,
) {
    if (interceptorRegistered) return;
    interceptorRegistered = true;

    if (onSessionExpired) {
        let handled = false;
        apiClient.interceptors.response.use((response, request) => {
            // A 401 on a signed-in page means the session is no longer valid: the
            // password was reset, the user signed out everywhere, or the cookie holds
            // a token this backend does not know. Without this the app sits there with
            // every call failing. The auth pages are skipped: a wrong password is a 401 too.
            // Only a request that carried a token says the session is gone; one sent
            // without a token (signed out, or before sign-in finished) proves nothing.
            if (
                response.status === 401
                && request?.headers?.get('Authorization')
                && !handled
                && typeof window !== 'undefined'
                && !window.location.pathname.startsWith('/auth/')
            ) {
                handled = true;
                onSessionExpired();
            }
            return response;
        });
    }

    apiClient.interceptors.request.use(async (request) => {
        // Business-level requests run inside the business the user picked (the backend
        // ignores the header where a route is not business-specific).
        const businessId = getActiveBusinessId();
        if (businessId !== null && !request.headers.get('X-Business-Id')) {
            request.headers.set('X-Business-Id', String(businessId));
        }
        if (request.headers.get('Authorization')) {
            return request;
        }
        try {
            const token = await getAccessToken();
            request.headers.set('Authorization', `Bearer ${token}`);
        } catch {
            // If token retrieval fails, let the request proceed without auth
        }
        return request;
    });
}
