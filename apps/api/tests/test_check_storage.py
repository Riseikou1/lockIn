import httpx
import pytest
from pydantic import SecretStr

from ai_buddy.check_storage import check


@pytest.mark.parametrize('failure', [None, 'credential', 'bucket', 'public'])
async def test_storage_check_separates_credential_and_bucket_errors_without_printing_secrets(test_settings, capsys, failure):
    secret = 'sb_secret_synthetic_credential'
    settings = test_settings.model_copy(update={'supabase_storage_key': SecretStr(secret)})
    paths = []

    def handle(request):
        paths.append(request.url.path)
        assert request.method == 'GET'
        assert request.headers['apikey'] == secret
        assert 'authorization' not in request.headers
        if request.url.path == '/auth/v1/admin/users':
            return httpx.Response(401, json={'message': secret}) if failure == 'credential' else httpx.Response(
                200, json={'users': [{'email': 'private@example.com'}]})
        if failure == 'bucket':
            return httpx.Response(400, json={'message': secret})
        return httpx.Response(200, json={'public': failure == 'public'})

    assert await check(settings, transport=httpx.MockTransport(handle)) == (failure is None)
    output = capsys.readouterr().out
    assert secret not in output and 'private@example.com' not in output
    if failure == 'credential':
        assert len(paths) == 1 and 'SUPABASE_STORAGE_KEY was rejected' in output
    elif failure == 'bucket':
        assert 'credential accepted' in output and 'bucket access returned HTTP 400' in output
    elif failure == 'public':
        assert 'must be private' in output
    else:
        assert 'Private upload bucket is accessible' in output
