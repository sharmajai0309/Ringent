import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { OrgConfigProvider, useOrgConfig } from './OrgConfigContext';

const {
    getCurrentOrganizationContextMock,
    getPreferencesMock,
    getUserConfigurationsMock,
    useAuthMock,
} = vi.hoisted(() => ({
    getCurrentOrganizationContextMock: vi.fn(),
    getPreferencesMock: vi.fn(),
    getUserConfigurationsMock: vi.fn(),
    useAuthMock: vi.fn(),
}));

vi.mock('@/client/sdk.gen', () => ({
    getCurrentOrganizationContextApiV1OrganizationsContextGet: getCurrentOrganizationContextMock,
    getPreferencesApiV1OrganizationsPreferencesGet: getPreferencesMock,
    getUserConfigurationsApiV1UserConfigurationsUserGet: getUserConfigurationsMock,
}));

vi.mock('@/lib/apiClient', () => ({
    createClientConfig: (config: unknown) => config,
    setupAuthInterceptor: vi.fn(),
}));

vi.mock('@/lib/auth', () => ({
    useAuth: useAuthMock,
}));

function ContextState() {
    const { error, loading, organizationPreferences } = useOrgConfig();

    return (
        <div>
            <span data-testid="loading">{String(loading)}</span>
            <span data-testid="error">{error?.message ?? ''}</span>
            <span data-testid="call-event-table">{String(organizationPreferences?.call_events.config?.table ?? '')}</span>
        </div>
    );
}

describe('OrgConfigProvider', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        useAuthMock.mockReturnValue({
            user: { id: 'user-1', provider: 'local' },
            isAuthenticated: true,
            loading: false,
            getAccessToken: vi.fn(async () => 'token'),
            redirectToLogin: vi.fn(),
            logout: vi.fn(async () => undefined),
            provider: 'local',
        });
        getCurrentOrganizationContextMock.mockResolvedValue({
            data: {
                organization_id: 1,
                organization_provider_id: null,
                model_services: {
                    config_source: 'empty',
                    has_model_configuration_v2: false,
                },
            },
            error: undefined,
        });
        getUserConfigurationsMock.mockResolvedValue({
            data: {},
            error: undefined,
        });
    });

    it('loads call-event settings with the existing preferences request', async () => {
        getPreferencesMock.mockResolvedValue({
            data: {
                timezone: 'Europe/Rome',
                call_events: {
                    enabled: true,
                    sink_type: 'bigquery',
                    config: { table: 'project.dataset.events', private_key: '********' },
                },
            },
        });
        render(<OrgConfigProvider><ContextState /></OrgConfigProvider>);
        await waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('false'));
        expect(screen.getByTestId('call-event-table').textContent).toBe('project.dataset.events');
        expect(getPreferencesMock).toHaveBeenCalledOnce();
        expect(getCurrentOrganizationContextMock).toHaveBeenCalledOnce();
        expect(getUserConfigurationsMock).toHaveBeenCalledOnce();
    });

    it('surfaces an HTTP error returned while loading organization preferences', async () => {
        getPreferencesMock.mockResolvedValue({
            data: undefined,
            error: { detail: 'Preferences unavailable' },
        });

        render(
            <OrgConfigProvider>
                <ContextState />
            </OrgConfigProvider>,
        );

        await waitFor(() => {
            expect(screen.getByTestId('loading').textContent).toBe('false');
        });
        expect(screen.getByTestId('error').textContent).toBe('Preferences unavailable');
    });

    it('holds a request made before sign-in loaded until it can carry the token', async () => {
        const signedIn = useAuthMock();
        useAuthMock.mockReturnValue({ ...signedIn, loading: true, isAuthenticated: false });
        getPreferencesMock.mockResolvedValue({ data: undefined, error: undefined });
        // A fresh module: the wait for sign-in is per page load, and earlier tests loaded it.
        vi.resetModules();
        const { OrgConfigProvider: FreshProvider } = await import('./OrgConfigContext');
        const { setupAuthInterceptor: freshSetup } = await import('@/lib/apiClient');
        const view = render(<FreshProvider><span /></FreshProvider>);

        const getToken = vi.mocked(freshSetup).mock.calls[0][1];
        let token: string | undefined;
        void getToken().then((t) => { token = t; });
        await new Promise((r) => setTimeout(r, 20));
        expect(token).toBeUndefined();

        useAuthMock.mockReturnValue(signedIn);
        view.rerender(<FreshProvider><span /></FreshProvider>);
        await waitFor(() => expect(token).toBe('token'));
    });
});
