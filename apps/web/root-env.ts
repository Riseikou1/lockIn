import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { parseEnv } from 'node:util';

const publicKeys = [
  'NEXT_PUBLIC_SUPABASE_URL',
  'NEXT_PUBLIC_SUPABASE_KEY',
  'NEXT_PUBLIC_API_URL',
  'NEXT_PUBLIC_SITE_URL',
  'NEXT_PUBLIC_LOCAL_EMAIL_AUTH',
  'NEXT_PUBLIC_KAKAO_PROFILE_IMAGE',
] as const;

export function readRootEnv() {
  try {
    return parseEnv(readFileSync(resolve(__dirname, '../../.env'), 'utf8'));
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return {};
    throw error;
  }
}

export function publicEnv(file = readRootEnv()) {
  const values: Record<string, string> = {};
  for (const key of publicKeys) {
    const value = process.env[key] ?? file[key];
    if (value !== undefined) values[key] = value;
  }
  return values;
}
