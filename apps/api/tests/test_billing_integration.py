import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from standardwebhooks import Webhook

from ai_buddy.billing import SCHEMA
from ai_buddy.config import Settings
from ai_buddy.main import create_app
from m5_provider import MockProviders, TEST_ENCRYPTION, TEST_KEY
from test_integration import live, pytestmark  # noqa: F401

SECRET = 'whsec_bG9ja2luLWJpbGxpbmctd2ViaG9vay10ZXN0LWtleQ=='
MANAGED_KEY = 'synthetic-managed-private-key-1234'


class Dodo:
    def __init__(self):
        self.metadata = {}
        self.checkout_calls = []
        self.product = 'pdt_0NvOv6FBRVyuZHSuY31Oy'
        self.subscription = 'sub_synthetic_' + uuid4().hex
        self.customer = 'cus_synthetic_' + uuid4().hex
        self.status = 'active'
        self.cancel_at_end = False
        self.refund = None
        self.dispute = None
        self.paid = True
        self.ends = datetime.now(timezone.utc) + timedelta(days=31)
        self.payment_calls = 0
        self.fail_checkout_once = False

    def payment(self):
        return {"payment_id": "pay_synthetic", "status": "succeeded" if self.paid else "failed", "total_amount": 999,
                "refund_status": self.refund, "dispute_status": self.dispute, "subscription_id": self.subscription,
                "subscription_ids": [self.subscription], "service_periods": [{"subscription_id": self.subscription,
                    "starts_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), "ends_at": self.ends.isoformat()}]}

    async def handle(self, request):
        assert request.url.host == 'test.dodopayments.com'
        assert request.headers['authorization'] == 'Bearer synthetic-dodo-secret'
        path = request.url.path
        if path == f'/products/{self.product}':
            return httpx.Response(200, json={"product_id": self.product, "name": "LockIn Pro", "price": {
                "type": "recurring_price", "price": 999, "currency": "USD", "payment_frequency_interval": "Month",
                "payment_frequency_count": 1, "subscription_period_interval": "Year", "subscription_period_count": 20}})
        if path == '/checkouts':
            body = json.loads(request.content)
            self.checkout_calls.append(body)
            self.metadata = body['metadata']
            assert body['product_cart'] == [{'product_id': self.product, 'quantity': 1}]
            assert body['subscription_data']['trial_period_days'] == 0
            assert request.headers.get('x-idempotency-key') == self.metadata['lockin_checkout_id']
            if self.fail_checkout_once:
                self.fail_checkout_once = False
                return httpx.Response(503, json={'message': 'Synthetic checkout failure'})
            return httpx.Response(200, json={"session_id": "cks_synthetic", "checkout_url": "https://checkout.dodopayments.com/test"})
        if path == f'/subscriptions/{self.subscription}':
            return httpx.Response(200, json={"subscription_id": self.subscription, "product_id": self.product,
                "status": self.status, "metadata": self.metadata, "customer": {"customer_id": self.customer},
                "cancel_at_next_billing_date": self.cancel_at_end, "next_billing_date": self.ends.isoformat()})
        if path == '/payments':
            self.payment_calls += 1
            assert request.url.params['subscription_id'] == self.subscription
            return httpx.Response(200, json={'items': [self.payment()]})
        if path == '/payments/pay_synthetic':
            return httpx.Response(200, json=self.payment())
        if path == f'/customers/{self.customer}/customer-portal/session':
            assert request.url.params['send_email'] == 'false'
            return httpx.Response(200, json={'link': 'https://customer.dodopayments.com/test'})
        raise AssertionError('Unexpected Dodo request: ' + path)


@pytest.fixture
def paid_app(live):
    provider = Dodo()
    settings = Settings().model_copy(update={
        'dodo_api_key': SecretStr('synthetic-dodo-secret'), 'dodo_webhook_key': SecretStr(SECRET),
        'openai_api_key': SecretStr(MANAGED_KEY), 'dodo_environment': 'test_mode',
        'app_site_url': 'http://127.0.0.1:3000', 'byok_encryption_key': TEST_ENCRYPTION,
        'pro_daily_requests': 2,
    })
    with TestClient(create_app(settings, model_transport=httpx.MockTransport(MockProviders().handle),
                               billing_transport=httpx.MockTransport(provider.handle))) as client:
        yield client, provider, live.parts


def deliver(client, provider, kind='subscription.active', event_id=None, **headers):
    body = {'type': kind, 'timestamp': datetime.now(timezone.utc).isoformat(),
            'data': {'subscription_id': provider.subscription, 'payment_id': 'pay_synthetic'}}
    raw = json.dumps(body)
    now = datetime.now(timezone.utc)
    event_id = event_id or 'msg_' + uuid4().hex
    signed = {'webhook-id': event_id, 'webhook-timestamp': str(int(now.timestamp())),
              'webhook-signature': Webhook(SECRET).sign(event_id, now, raw), 'content-type': 'application/json'}
    return client.post('/v1/billing/webhook', content=raw, headers={**signed, **headers})


def test_checkout_binding_verified_activation_portal_and_isolation(paid_app):
    api, provider, (_, _, [(owner_id, auth, *_), (_, other, *_)], _, _) = paid_app
    assert api.post('/v1/billing/checkout').status_code == 401
    assert api.post('/v1/billing/checkout', headers=auth, json={'product_id': 'arbitrary-untrusted-id'}).status_code == 200
    assert provider.metadata['lockin_owner_id'] == owner_id
    assert provider.checkout_calls[0]['return_url'] == 'http://127.0.0.1:3000/workspace/settings?billing=return'
    assert api.post('/v1/billing/checkout', headers=auth).status_code == 200
    assert len(provider.checkout_calls) == 1
    assert not api.get('/v1/billing/status', headers=auth).json()['active']
    assert not api.get('/v1/billing/status?billing=return&status=succeeded', headers=auth).json()['active']
    provider.paid = False
    assert deliver(api, provider).status_code == 200
    assert not api.get('/v1/billing/status', headers=auth).json()['active']
    provider.paid = True
    assert deliver(api, provider).status_code == 200
    status = api.get('/v1/billing/status', headers=auth).json()
    assert status['active'] and status['access_mode'] == 'pro'
    assert MANAGED_KEY not in json.dumps(status)
    assert not api.get('/v1/billing/status', headers=other).json()['active']
    assert api.post('/v1/billing/portal', headers=other).status_code == 404
    assert api.post('/v1/billing/portal', headers=auth).status_code == 200
    assert api.post('/v1/billing/checkout', headers=auth).status_code == 409
    info = api.get('/v1/ai/connections', headers=auth).json()
    assert info['connections'] == [] and info['managed']['active'] and info['access_mode'] == 'pro'
    assert MANAGED_KEY not in json.dumps(info)


def test_invalid_replayed_delayed_and_unbound_webhooks(paid_app):
    api, provider, (_, _, [(_, auth, *_), _], _, _) = paid_app
    api.post('/v1/billing/checkout', headers=auth).raise_for_status()
    assert deliver(api, provider, **{'webhook-signature': 'v1,invalid'}).status_code == 400
    assert deliver(api, provider, **{'webhook-timestamp': '1'}).status_code == 400
    assert not api.get('/v1/billing/status', headers=auth).json()['active']
    duplicate = 'msg_' + uuid4().hex
    deliver(api, provider, event_id=duplicate).raise_for_status()
    calls = provider.payment_calls
    deliver(api, provider, event_id=duplicate).raise_for_status()
    assert provider.payment_calls == calls
    # A delayed activation event reads the current cancelled provider state.
    provider.status = 'cancelled'
    deliver(api, provider, kind='subscription.active').raise_for_status()
    assert not api.get('/v1/billing/status', headers=auth).json()['active']
    provider.metadata['lockin_checkout_id'] = str(uuid4())
    provider.status = 'active'
    deliver(api, provider).raise_for_status()
    assert not api.get('/v1/billing/status', headers=auth).json()['active']
    assert api.post('/v1/billing/checkout', headers=auth).status_code == 200
    assert len(provider.checkout_calls) == 2


def test_cancel_at_end_renewal_failure_refund_and_dispute(paid_app):
    api, provider, (_, _, [(_, auth, *_), _], _, _) = paid_app
    api.post('/v1/billing/checkout', headers=auth).raise_for_status()
    provider.cancel_at_end = True
    deliver(api, provider).raise_for_status()
    status = api.get('/v1/billing/status', headers=auth).json()
    assert status['active'] and status['cancel_at_period_end']
    provider.status = 'past_due'
    provider.ends = datetime.now(timezone.utc) - timedelta(seconds=1)
    deliver(api, provider, kind='payment.failed').raise_for_status()
    assert not api.get('/v1/billing/status', headers=auth).json()['active']
    provider.status = 'active'
    provider.ends = datetime.now(timezone.utc) + timedelta(days=31)
    provider.refund = 'full'
    deliver(api, provider, kind='refund.succeeded').raise_for_status()
    assert not api.get('/v1/billing/status', headers=auth).json()['active']
    provider.refund = None
    provider.dispute = 'dispute_opened'
    deliver(api, provider, kind='dispute.opened').raise_for_status()
    assert not api.get('/v1/billing/status', headers=auth).json()['active']
    provider.dispute = 'dispute_won'
    deliver(api, provider, kind='dispute.won').raise_for_status()
    assert api.get('/v1/billing/status', headers=auth).json()['active']
    provider.product = 'pdt_unrelated_product'
    deliver(api, provider, kind='subscription.plan_changed').raise_for_status()
    changed = api.get('/v1/billing/status', headers=auth).json()
    assert not changed['active'] and changed['can_manage']


def test_paid_user_uses_server_key_with_limits_and_byok_switch(paid_app, caplog):
    api, provider, (_, _, [(owner_id, auth, *_), (_, other, *_)], _, _) = paid_app
    thread = api.post('/v1/chat', headers=auth, json={'scope': 'general'}).json()['id']
    def send(headers=auth, **extra):
        return api.post(f'/v1/chat/{thread}/turns', headers=headers,
                        json={'request_id': str(uuid4()), 'question': 'Explain a concept.', **extra})
    assert send().status_code == 409
    api.post('/v1/billing/checkout', headers=auth).raise_for_status()
    deliver(api, provider).raise_for_status()
    assert send(provider='anthropic', model='claude-new-expensive').status_code == 422
    assert send().status_code == 200
    assert send().status_code == 200
    limited = send()
    assert 'pro_daily_limit' in limited.text
    assert api.get('/v1/billing/status', headers=auth).json()['requests_today'] == 2
    with psycopg.connect(Settings().database_url.get_secret_value()) as conn:
        conn.execute("select set_config('ai_buddy.owner_id',%s,true)", (owner_id,))
        assert conn.execute(f"select output_tokens from {SCHEMA}.billing_ai_usage").fetchone() == (24,)
    assert api.put('/v1/billing/access', headers=other, json={'access_mode': 'pro'}).status_code == 402
    api.put('/v1/ai/connections/openai', headers=auth,
            json={'model': 'gpt-6.1-terra', 'key': TEST_KEY}).raise_for_status()
    api.put('/v1/billing/access', headers=auth, json={'access_mode': 'byok'}).raise_for_status()
    assert send().status_code == 200
    assert MANAGED_KEY not in caplog.text
    assert MANAGED_KEY not in api.get('/v1/ai/connections', headers=auth).text


def test_private_billing_tables_have_no_data_api_access(paid_app):
    _, _, (_, supa, [(_, auth, *_), _], _, _) = paid_app
    assert supa.get('/rest/v1/billing_subscriptions', headers=auth).status_code == 404
    with psycopg.connect(Settings().database_url.get_secret_value()) as conn:
        for table in ['billing_checkouts','billing_subscriptions','billing_ai_usage','billing_ai_requests','billing_events','billing_preferences']:
            assert conn.execute(f"select count(*) from {SCHEMA}.{table}").fetchone() == (0,)
            assert conn.execute('select has_table_privilege(%s,%s,%s)', ('authenticated', f'{SCHEMA}.{table}', 'SELECT')).fetchone() == (False,)


def test_expiry_without_webhook_blocks_managed_ai_and_ai_outage_keeps_portal_available(paid_app):
    api, provider, (_, _, [(owner_id, auth, *_), _], _, _) = paid_app
    api.post('/v1/billing/checkout', headers=auth).raise_for_status()
    deliver(api, provider).raise_for_status()
    api.put('/v1/billing/access', headers=auth, json={'access_mode': 'pro'}).raise_for_status()
    with psycopg.connect(Settings().database_url.get_secret_value()) as conn:
        conn.execute("select set_config('ai_buddy.owner_id',%s,true)", (owner_id,))
        conn.execute(f"update {SCHEMA}.billing_subscriptions set paid_until=now()-interval '1 second'")
    assert not api.get('/v1/billing/status', headers=auth).json()['active']
    thread = api.post('/v1/chat', headers=auth, json={'scope': 'general'}).json()['id']
    blocked = api.post(f'/v1/chat/{thread}/turns', headers=auth,
                       json={'request_id': str(uuid4()), 'question': 'Explain a concept.'})
    assert blocked.status_code == 402
    # Provider payment state can still be synchronized and managed if the AI key is unavailable.
    api.app.state.billing.settings.openai_api_key = None
    deliver(api, provider).raise_for_status()
    status = api.get('/v1/billing/status', headers=auth).json()
    assert status['active'] and not status['configured'] and status['can_manage']
    assert api.post('/v1/billing/portal', headers=auth).status_code == 200


def test_checkout_failure_reuses_committed_account_binding_on_retry(paid_app):
    api, provider, (_, _, [(_, auth, *_), _], _, _) = paid_app
    provider.fail_checkout_once = True
    assert api.post('/v1/billing/checkout', headers=auth).status_code == 503
    original_id = provider.checkout_calls[0]['metadata']['lockin_checkout_id']
    assert api.post('/v1/billing/checkout', headers=auth).status_code == 200
    assert provider.checkout_calls[1]['metadata']['lockin_checkout_id'] == original_id
    deliver(api, provider).raise_for_status()
    assert api.get('/v1/billing/status', headers=auth).json()['active']
