import { cookies } from 'next/headers';
import { NextRequest, NextResponse } from 'next/server';

import { OSS_TOKEN_COOKIE, OSS_USER_COOKIE, sessionCookieOptions } from '@/lib/auth/cookies';

const SESSION_MAX_AGE = 60 * 60 * 24 * 30;

export async function POST(request: NextRequest) {
  const body = await request.json().catch(() => null);
  const token = body?.token;
  const user = body?.user;

  if (typeof token !== 'string' || !token) {
    return NextResponse.json({ error: 'Missing token' }, { status: 400 });
  }

  const cookieStore = await cookies();
  const options = sessionCookieOptions(request, SESSION_MAX_AGE);

  cookieStore.set(OSS_TOKEN_COOKIE, token, options);
  if (user && typeof user === 'object') {
    cookieStore.set(OSS_USER_COOKIE, JSON.stringify(user), options);
  } else {
    cookieStore.delete(OSS_USER_COOKIE);
  }

  return NextResponse.json({ success: true });
}
