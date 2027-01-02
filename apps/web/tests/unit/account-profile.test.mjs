import assert from 'node:assert/strict';
import test from 'node:test';
import { accountProfile, providerName } from '../../src/lib/account-profile.ts';

const user = (data = {}) => ({ id: 'student-1', email: 'student@example.com', app_metadata: {}, user_metadata: {}, ...data });

test('Google display name and picture use provider metadata', () => {
  const profile = accountProfile(user({ app_metadata: { provider: 'google' },
    user_metadata: { full_name: 'A Student', picture: 'https://lh3.googleusercontent.com/example' } }));
  assert.equal(profile.name, 'A Student');
  assert.equal(profile.avatar, 'https://lh3.googleusercontent.com/example');
  assert.equal(providerName(profile.provider), 'Google');
});

test('Kakao nickname and nested photo work without a shared email', () => {
  const profile = accountProfile(user({ email: undefined, app_metadata: { provider: 'custom:kakao' },
    user_metadata: { kakao_account: { profile: { nickname: '학생', profile_image_url: 'http://k.kakaocdn.net/profile.jpg' } } } }));
  assert.equal(profile.name, '학생');
  assert.equal(profile.avatar, 'https://k.kakaocdn.net/profile.jpg');
  assert.equal(profile.email, null);
  assert.equal(providerName(profile.provider), 'Kakao');
});

test('latest linked identity wins over stale merged metadata and the original provider', () => {
  const profile = accountProfile(user({ app_metadata: { provider: 'google' },
    user_metadata: { full_name: 'Old Google name', picture: 'https://google.example/old.jpg' },
    identities: [
      { provider: 'google', last_sign_in_at: '2027-01-01T00:00:00Z', identity_data: { full_name: 'Old Google name' } },
      { provider: 'custom:kakao', last_sign_in_at: '2027-01-02T00:00:00Z', identity_data: { nickname: 'Kakao name' } },
    ] }));
  assert.equal(profile.provider, 'custom:kakao');
  assert.equal(profile.name, 'Kakao name');
  assert.equal(profile.avatar, null);
});

test('missing metadata and unsafe photo URLs fall back to initials', () => {
  for (const picture of ['javascript:alert(1)', 'data:image/svg+xml,test', 'http://unknown.example/image',
    'https://name:password@example.com/photo', 'not a url', '']) {
    assert.equal(accountProfile(user({ user_metadata: { picture } })).avatar, null);
  }
  assert.equal(accountProfile(user()).name, null);
  assert.equal(providerName(accountProfile(user()).provider), 'Email');
});
