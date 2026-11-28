import { beforeEach, describe, expect, it, vi } from 'vitest';

type ResponseFn = (response: { status: number }, request?: Request) => unknown;

const signed = new Request('http://api/x', { headers: { Authorization: 'Bearer token' } });

function fakeClient() {
    const responseFns: ResponseFn[] = [];
    const client = {
        interceptors: {
            request: { use: vi.fn() },
            response: { use: (fn: ResponseFn) => responseFns.push(fn) },
        },
    };
    return { client, responseFns };
}

describe('setupAuthInterceptor session expiry', () => {
    beforeEach(() => {
        vi.resetModules();
        vi.stubGlobal('window', { location: { pathname: '/workflow' } });
    });

    async function setup(onExpired: () => void) {
        const { setupAuthInterceptor } = await import('./apiClient');
        const { client, responseFns } = fakeClient();
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        setupAuthInterceptor(client as any, async () => 'token', onExpired);
        return responseFns[0];
    }

    it('signs the user out on a 401, once', async () => {
        const onExpired = vi.fn();
        const handle = await setup(onExpired);
        handle({ status: 200 }, signed);
        expect(onExpired).not.toHaveBeenCalled();
        handle({ status: 401 }, signed);
        handle({ status: 401 }, signed);
        expect(onExpired).toHaveBeenCalledTimes(1);
    });

    it('ignores a 401 on the auth pages (wrong password)', async () => {
        vi.stubGlobal('window', { location: { pathname: '/auth/login' } });
        const onExpired = vi.fn();
        const handle = await setup(onExpired);
        handle({ status: 401 }, signed);
        expect(onExpired).not.toHaveBeenCalled();
    });

    it('ignores a 401 on a request sent without a token', async () => {
        const onExpired = vi.fn();
        const handle = await setup(onExpired);
        handle({ status: 401 }, new Request('http://api/x'));
        expect(onExpired).not.toHaveBeenCalled();
    });
});


describe('setupAuthInterceptor business header', () => {
    beforeEach(() => {
        vi.resetModules();
        vi.stubGlobal('window', { location: { pathname: '/crm' } });
    });

    it('sends the selected business with every request, and none when no business is chosen', async () => {
        const { setupAuthInterceptor } = await import('./apiClient');
        const { setActiveBusinessId } = await import('./business');
        const requestFns: ((r: Request) => Promise<Request>)[] = [];
        const client = { interceptors: { request: { use: (fn: (r: Request) => Promise<Request>) => requestFns.push(fn) }, response: { use: vi.fn() } } };
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        setupAuthInterceptor(client as any, async () => 'token');
        const run = requestFns[0];

        setActiveBusinessId(null);
        expect((await run(new Request('http://api/x'))).headers.get('X-Business-Id')).toBeNull();

        setActiveBusinessId(12);
        const first = await run(new Request('http://api/x'));
        expect(first.headers.get('X-Business-Id')).toBe('12');
        expect(first.headers.get('Authorization')).toBe('Bearer token');
        // A request that already names a business keeps it.
        const own = await run(new Request('http://api/x', { headers: { 'X-Business-Id': '3', Authorization: 'Bearer t' } }));
        expect(own.headers.get('X-Business-Id')).toBe('3');
    });
});
