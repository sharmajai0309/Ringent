// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

const cookieValues = new Map<string, string>();

vi.mock('next/headers', () => ({
  cookies: vi.fn(async () => ({
    get: (name: string) =>
      cookieValues.has(name) ? { value: cookieValues.get(name) } : undefined,
  })),
}));

vi.mock('@/lib/auth/config', () => ({
  getAuthProvider: vi.fn(async () => 'local'),
}));

import { OSS_TOKEN_COOKIE, OSS_USER_COOKIE } from '@/lib/auth/cookies';

import { GET } from './route';

describe('GET /api/auth/oss', () => {
  beforeEach(() => {
    cookieValues.clear();
  });

  it('returns 401 without a token cookie', async () => {
    expect((await GET()).status).toBe(401);
  });

  it('returns the stored user', async () => {
    cookieValues.set(OSS_TOKEN_COOKIE, 'tok-1');
    cookieValues.set(OSS_USER_COOKIE, JSON.stringify({ id: 'u1' }));

    expect(await (await GET()).json()).toEqual({ token: 'tok-1', user: { id: 'u1' } });
  });

  // A corrupt user cookie used to throw here on every request, so the app
  // could not load until the browser's cookies were cleared by hand.
  it.each(['undefined', '{not json', ''])(
    'falls back to a default user when the user cookie is %j',
    async (value) => {
      cookieValues.set(OSS_TOKEN_COOKIE, 'tok-1');
      cookieValues.set(OSS_USER_COOKIE, value);

      const response = await GET();

      expect(response.status).toBe(200);
      expect((await response.json()).user).toMatchObject({ provider: 'local' });
    },
  );
});
