"""Read-only checks for the configured server key and private upload bucket."""
import asyncio
from urllib.parse import urlsplit

import httpx
from pydantic import ValidationError

from .config import BUCKET, Settings
from .supabase import storage_headers


async def check(settings: Settings, *, transport=None) -> bool:
    print(f"Supabase project: {urlsplit(settings.supabase_url).hostname}")
    headers = storage_headers(settings.supabase_storage_key.get_secret_value())
    async with httpx.AsyncClient(base_url=settings.supabase_url, timeout=15, trust_env=False,
                                 transport=transport) as client:
        try:
            # Request one entry to verify admin access; never print the response.
            credential = await client.get('/auth/v1/admin/users', headers=headers,
                                          params={'page': 1, 'per_page': 1})
            if credential.status_code in {401, 403}:
                print(f"FAIL: SUPABASE_STORAGE_KEY was rejected (HTTP {credential.status_code}). "
                      "Copy the server secret from this exact project's API Keys page. "
                      "Update Render separately from local .env.")
                return False
            if not credential.is_success:
                print(f"FAIL: Server credential check returned HTTP {credential.status_code}.")
                return False
            print('PASS: Server credential accepted.')
            bucket = await client.get(f'/storage/v1/bucket/{BUCKET}', headers=headers)
            if not bucket.is_success:
                print(f"FAIL: Upload bucket access returned HTTP {bucket.status_code}.")
                return False
            if bucket.json().get('public') is not False:
                print('FAIL: Upload bucket must be private.')
                return False
            print('PASS: Private upload bucket is accessible.')
            return True
        except (httpx.HTTPError, ValueError, AttributeError):
            print('FAIL: Could not complete the Storage checks. Check connectivity and service health.')
            return False


def main():
    try:
        settings = Settings()
    except ValidationError as error:
        fields = ', '.join(str(item['loc'][0]) for item in error.errors())
        print(f'FAIL: Invalid or missing configuration: {fields}')
        raise SystemExit(1) from None
    raise SystemExit(0 if asyncio.run(check(settings)) else 1)


if __name__ == '__main__':
    main()
