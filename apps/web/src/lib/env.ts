function loopback(hostname: string) {
  return ['127.0.0.1', 'localhost', '[::1]'].includes(hostname);
}

function origin(value: string | undefined) {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.username || url.password || url.pathname !== '/' || url.search || url.hash) return null;
    if (url.protocol !== 'https:' && !(url.protocol === 'http:' && loopback(url.hostname))) return null;
    return url.origin;
  } catch {
    return null;
  }
}

export const authUrl = origin(process.env.NEXT_PUBLIC_SUPABASE_URL);
export const authKey = process.env.NEXT_PUBLIC_SUPABASE_KEY;
export const apiOrigin = origin(process.env.NEXT_PUBLIC_API_URL);
export const siteOrigin = origin(process.env.NEXT_PUBLIC_SITE_URL);
export const appConfigured = Boolean(authUrl && authKey && apiOrigin && siteOrigin);
export const kakaoProfileImageEnabled = process.env.NEXT_PUBLIC_KAKAO_PROFILE_IMAGE === 'true';
export const localEmailEnabled = Boolean(
  process.env.NEXT_PUBLIC_LOCAL_EMAIL_AUTH === 'true' && authUrl && siteOrigin
  && loopback(new URL(authUrl).hostname) && loopback(new URL(siteOrigin).hostname),
);
