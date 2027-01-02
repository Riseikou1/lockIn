import type { User } from '@supabase/supabase-js';

export type AccountProfile = {
  id: string; email: string | null; name: string | null; avatar: string | null; provider: string;
};

function text(...values: unknown[]): string | null {
  return values.find((value): value is string => typeof value === 'string' && !!value.trim())?.trim() ?? null;
}

function avatarUrl(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol === 'http:' && url.hostname.endsWith('.kakaocdn.net')) url.protocol = 'https:';
    return url.protocol === 'https:' && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

export function accountProfile(user: Pick<User, 'id' | 'email' | 'app_metadata' | 'user_metadata' | 'identities'>): AccountProfile {
  // Identity metadata belongs to the latest sign-in; merged user metadata can belong
  // to a different linked provider. This data is used only for presentation.
  const identities = [...(user.identities ?? [])].sort((a, b) =>
    (Date.parse(b.last_sign_in_at ?? '') || 0) - (Date.parse(a.last_sign_in_at ?? '') || 0));
  const identity = identities[0];
  const metadata = identities.length <= 1 ? { ...user.user_metadata, ...identity?.identity_data }
    : identity?.identity_data ?? {};
  const kakao = metadata.kakao_account?.profile ?? metadata.profile ?? {};
  return {
    id: user.id,
    email: user.email ?? text(metadata.email),
    name: text(metadata.full_name, metadata.name, metadata.nickname, metadata.preferred_username,
      metadata.properties?.nickname, kakao.nickname),
    avatar: avatarUrl(text(metadata.avatar_url, metadata.picture, metadata.profile_image_url,
      metadata.profile_image, metadata.properties?.profile_image, kakao.profile_image_url)),
    provider: identity?.provider ?? user.app_metadata?.provider ?? 'email',
  };
}

export function providerName(provider: string): string {
  return ({ google: 'Google', kakao: 'Kakao', 'custom:kakao': 'Kakao', email: 'Email' })[provider] ?? provider;
}
