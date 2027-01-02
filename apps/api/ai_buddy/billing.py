"""Account-bound Dodo subscriptions and metered, server-owned AI access."""
import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from dodopayments import APIError
import psycopg
from psycopg_pool import PoolTimeout
from fastapi import APIRouter, Depends, Request
from standardwebhooks.webhooks import WebhookVerificationError

from .ai import Adapter
from .database import one, scoped
from .errors import AppError
from .knowledge.routes import SmallRequests
from .models import Payload, Profile

SCHEMA = "ai_buddy_private"
log = logging.getLogger("uvicorn.error")


def unavailable():
    return AppError(503, "billing_unavailable", "Subscription billing is unavailable. Try again shortly.")


def date(value):
    if isinstance(value, datetime):
        result = value
    else:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("A billing timestamp must include its time zone")
    return result


def data(value):
    return value if isinstance(value, dict) else value.model_dump(mode="json")


def payment_period_end(payments, subscription, now):
    """Only successful, unrefunded service periods confer paid access."""
    ends = []
    for payment in payments:
        item = data(payment)
        if (item.get("status") != "succeeded" or item.get("total_amount", 0) <= 0
                or item.get("refund_status") == "full"
                or item.get("dispute_status") not in {None, "dispute_won", "dispute_cancelled"}):
            continue
        for period in item.get("service_periods", []):
            if period.get("subscription_id") == subscription and date(period["starts_at"]) <= now:
                ends.append(date(period["ends_at"]))
    return max(ends) if ends else None


def redirect_url(value):
    url = urlsplit(value or "")
    if (url.scheme != "https" or url.username or url.password or url.port not in {None, 443}
            or not (url.hostname == "dodopayments.com" or (url.hostname or "").endswith(".dodopayments.com"))):
        raise unavailable()
    return value


class AccessInput(Payload):
    access_mode: Literal["pro", "byok", "auto"]


class Billing:
    def __init__(self, pool, sdk, settings):
        self.pool, self.sdk, self.settings = pool, sdk, settings
        self.environment = settings.dodo_environment
        self.product_id = settings.dodo_product_id
        self.slots = asyncio.Semaphore(4)
        self.offer = None
        self.offer_until = 0

    @property
    def enabled(self):
        return bool(self.sdk and self.settings.dodo_webhook_key)

    @property
    def configured(self):
        return bool(self.enabled and self.settings.openai_api_key)

    @property
    def return_url(self):
        origin = self.settings.app_site_url or self.settings.allowed_origins[0]
        return f"{origin}/workspace/settings?billing=return"

    async def entitled(self, conn):
        if not self.enabled:
            return None
        return await one(conn, f"""select * from {SCHEMA}.billing_subscriptions
            where environment=%s and product_id=%s and status in ('active','past_due')
              and paid_until > now() order by paid_until desc limit 1""", (self.environment, self.product_id))

    async def mode(self, conn):
        if not self.enabled:
            return "byok"
        preference = await one(conn, f"select access_mode from {SCHEMA}.billing_preferences")
        mode = preference["access_mode"] if preference else "auto"
        active = await self.entitled(conn)
        if mode == "pro" and not active:
            raise AppError(402, "pro_required", "Your Pro subscription is not active. Manage it in Settings or use your own API key.")
        if active and mode != "byok" and not self.settings.openai_api_key:
            raise AppError(503, "managed_unavailable", "Included AI is temporarily unavailable. You can still manage your subscription.")
        return "pro" if active and mode != "byok" else "byok"

    async def product(self):
        if not self.configured:
            raise unavailable()
        now = asyncio.get_running_loop().time()
        if self.offer and self.offer_until > now:
            return self.offer
        try:
            product = data(await self.sdk.products.retrieve(self.product_id))
            price = product["price"]
            if (price.get("type") != "recurring_price" or price.get("payment_frequency_interval") != "Month"
                    or price.get("payment_frequency_count") != 1 or price.get("price", 0) <= 0):
                raise AppError(503, "billing_product_invalid", "The monthly subscription product needs configuration.")
            self.offer = {"amount": price["price"], "currency": price["currency"], "name": product.get("name", "LockIn Pro")}
            self.offer_until = now + 300
            return self.offer
        except (APIError, KeyError, ValueError, TypeError):
            raise unavailable() from None

    async def status(self, owner):
        result = {"configured": self.configured, "environment": self.environment, "active": False,
                  "status": "none", "paid_until": None, "cancel_at_period_end": False, "can_manage": False,
                  "model": self.settings.pro_ai_model, "daily_request_limit": self.settings.pro_daily_requests,
                  "daily_output_token_limit": self.settings.pro_daily_output_tokens, "requests_today": 0,
                  "access_mode": "byok", "price": None}
        if not self.enabled:
            return result
        async with scoped(self.pool, owner) as conn:
            subscription = await one(conn, f"""select * from {SCHEMA}.billing_subscriptions
                where environment=%s order by paid_until desc nulls last, verified_at desc limit 1""",
                                     (self.environment,))
            result["active"] = bool(await self.entitled(conn))
            preference = await one(conn, f"select access_mode from {SCHEMA}.billing_preferences")
            result["access_mode"] = "pro" if result["active"] and (not preference or preference["access_mode"] != "byok") else "byok"
            if subscription:
                result.update({key: subscription[key] for key in ("status", "paid_until", "cancel_at_period_end")})
                result["can_manage"] = True
            usage = await one(conn, f"select requests from {SCHEMA}.billing_ai_usage where day=(now() at time zone 'UTC')::date")
            result["requests_today"] = usage["requests"] if usage else 0
        try:
            result["price"] = await self.product()
        except AppError:
            pass
        return result

    async def checkout(self, profile):
        await self.product()
        async with self.slots, scoped(self.pool, profile.id) as conn:
            await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 97021))", (str(profile.id),))
            # Also prevent a second subscription after the user opts to use BYOK.
            if await self.entitled(conn):
                raise AppError(409, "already_subscribed", "You already have Pro. Use Manage subscription to change it.")
            if await one(conn, f"""select 1 from {SCHEMA}.billing_subscriptions where environment=%s
                and product_id=%s and status in ('pending','active','past_due','on_hold','paused') limit 1""",
                         (self.environment, self.product_id)):
                raise AppError(409, "already_subscribed", "A subscription already exists. Manage it to update payment or cancel.")
            checkout = await one(conn, f"""select c.* from {SCHEMA}.billing_checkouts c where environment=%s
                and product_id=%s and created_at > now()-interval '30 minutes'
                and not exists (select 1 from {SCHEMA}.billing_subscriptions s where s.checkout_id=c.id)
                order by created_at desc limit 1""",
                                 (self.environment, self.product_id))
            if checkout and checkout["checkout_url"]:
                return {"url": redirect_url(checkout["checkout_url"])}
            if not checkout:
                checkout = await one(conn, f"""insert into {SCHEMA}.billing_checkouts(id,owner_id,environment,product_id)
                    values (%s,%s,%s,%s) returning *""", (uuid4(), profile.id, self.environment, self.product_id))
        # Commit the intent before calling Dodo so a timeout/retry reuses the
        # same idempotency key and webhook ownership binding.
        params = {"product_cart": [{"product_id": self.product_id, "quantity": 1}],
                  "return_url": self.return_url, "session_expires_in_minutes": 30,
                  "cancel_url": self.return_url.replace('billing=return', 'billing=cancelled'),
                  "subscription_data": {"trial_period_days": 0},
                  "metadata": {"lockin_owner_id": str(profile.id), "lockin_checkout_id": str(checkout["id"])},
                  "idempotency_key": str(checkout["id"])}
        if profile.email:
            params["customer"] = {"email": profile.email, "name": profile.email.split('@')[0]}
        try:
            async with self.slots:
                session = await self.sdk.checkout_sessions.create(**params)
                url = redirect_url(session.checkout_url)
        except APIError:
            raise unavailable() from None
        async with scoped(self.pool, profile.id) as conn:
            await conn.execute(f"""update {SCHEMA}.billing_checkouts set session_id=%s,checkout_url=%s where id=%s""",
                               (session.session_id, url, checkout["id"]))
        return {"url": url}

    async def portal(self, owner):
        if not self.enabled:
            raise unavailable()
        async with scoped(self.pool, owner) as conn:
            row = await one(conn, f"""select customer_id from {SCHEMA}.billing_subscriptions
                where environment=%s order by verified_at desc limit 1""", (self.environment,))
        if not row:
            raise AppError(404, "subscription_not_found", "There is no subscription to manage for this account.")
        try:
            result = await self.sdk.customers.customer_portal.create(row["customer_id"], send_email=False,
                                                                    return_url=self.return_url.replace('billing=return', 'billing=managed'))
            return {"url": redirect_url(result.link)}
        except APIError:
            raise unavailable() from None

    async def sync(self, subscription_id, event_id, event_type):
        # Serializing before the remote read prevents out-of-order webhooks from
        # overwriting fresh state with an older in-flight provider response.
        async with self.slots, self.pool.connection() as conn:
            await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s,97022))",
                               (self.environment + ':' + subscription_id,))
            try:
                subscription = data(await self.sdk.subscriptions.retrieve(subscription_id))
                actual_product = subscription["product_id"]
                metadata = subscription.get("metadata", {})
                owner = UUID(str(metadata["lockin_owner_id"]))
                checkout_id = UUID(str(metadata["lockin_checkout_id"]))
            except APIError:
                raise unavailable() from None
            except (KeyError, ValueError, TypeError):
                return  # A subscription created outside this app does not grant access.
            await conn.execute("select set_config('ai_buddy.owner_id',%s,true)", (str(owner),))
            binding = await one(conn, f"""select id from {SCHEMA}.billing_checkouts
                where id=%s and environment=%s and product_id=%s""", (checkout_id, self.environment, self.product_id))
            if not binding:
                return
            duplicate = await one(conn, f"""select 1 from {SCHEMA}.billing_events
                where environment=%s and event_id=%s and subscription_id=%s""", (self.environment, event_id, subscription_id))
            if duplicate:
                return
            try:
                payments = await self.sdk.payments.list(subscription_id=subscription_id, status="succeeded",
                                                      sort_by="created_at", sort_order="desc", page_size=100)
                end = payment_period_end(payments.items, subscription_id, datetime.now(timezone.utc))
                customer = subscription["customer"]["customer_id"]
                status = subscription["status"]
                cancel = bool(subscription.get("cancel_at_next_billing_date"))
            except APIError:
                raise unavailable() from None
            except (ValueError, KeyError, TypeError):
                raise AppError(503, "billing_sync_failed", "The subscription could not be verified. It will be retried.") from None
            await conn.execute(f"""insert into {SCHEMA}.billing_subscriptions
                (environment,subscription_id,owner_id,checkout_id,product_id,customer_id,status,paid_until,cancel_at_period_end)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict(environment,subscription_id) do update set
                status=excluded.status,paid_until=excluded.paid_until,cancel_at_period_end=excluded.cancel_at_period_end,
                customer_id=excluded.customer_id,product_id=excluded.product_id,verified_at=now()""",
                               (self.environment, subscription_id, owner, checkout_id, actual_product, customer, status, end, cancel))
            await conn.execute(f"""insert into {SCHEMA}.billing_events
                (environment,event_id,subscription_id,owner_id,event_type) values (%s,%s,%s,%s,%s)""",
                               (self.environment, event_id, subscription_id, owner, event_type))
            if actual_product == self.product_id and status in {"active", "past_due"} and end and end > datetime.now(timezone.utc):
                # Lock the initial paid choice to Pro; expiry must not silently
                # start billing a previously saved personal provider key.
                await conn.execute(f"""insert into {SCHEMA}.billing_preferences(owner_id,access_mode) values (%s,'pro')
                    on conflict(owner_id) do nothing""", (owner,))

    async def webhook(self, raw, headers):
        if not self.enabled:
            raise unavailable()
        try:
            self.sdk.webhooks.unwrap(raw.decode('utf-8'), headers=headers)
            event = json.loads(raw)
        except (WebhookVerificationError, ValueError, TypeError, UnicodeError):
            raise AppError(400, "invalid_webhook", "The webhook signature or payload is invalid.") from None
        if not isinstance(event, dict):
            raise AppError(400, "invalid_webhook", "The webhook payload is invalid.")
        kind, body = event.get("type", ""), event.get("data", {})
        event_id = headers.get("webhook-id", "")
        if not isinstance(kind, str) or not isinstance(body, dict) or not event_id or len(event_id) > 200:
            raise AppError(400, "invalid_webhook", "The webhook payload is invalid.")
        subscriptions = []
        if kind.startswith("subscription."):
            subscriptions = [body.get("subscription_id")]
        elif kind.startswith(("payment.", "refund.", "dispute.")):
            payment_id = body.get("payment_id")
            if payment_id:
                try:
                    payment = data(await self.sdk.payments.retrieve(payment_id))
                except APIError:
                    raise unavailable() from None
                subscriptions = payment.get("subscription_ids") or [payment.get("subscription_id")]
        valid = (value for value in subscriptions if isinstance(value, str) and 0 < len(value) <= 120)
        for subscription in list(dict.fromkeys(valid))[:10]:
            await self.sync(subscription, event_id, kind)
        return {"received": True}

    async def reserve_ai(self, owner, maximum):
        async with scoped(self.pool, owner) as conn:
            if not await self.entitled(conn):
                raise AppError(402, "pro_required", "An active Pro subscription is required for managed AI.")
            day = (await one(conn, "select (now() at time zone 'UTC')::date as day"))["day"]
            await conn.execute(f"""insert into {SCHEMA}.billing_ai_usage(owner_id,day) values (%s,%s)
                on conflict do nothing""", (owner, day))
            row = await one(conn, f"""update {SCHEMA}.billing_ai_usage set requests=requests+1,output_tokens=output_tokens+%s
                where day=%s and requests < %s and output_tokens+%s <= %s returning day""",
                            (maximum, day, self.settings.pro_daily_requests, maximum, self.settings.pro_daily_output_tokens))
            if not row:
                raise AppError(429, "pro_daily_limit", "Your daily Pro AI allowance has been reached. It resets at midnight UTC.")
            request_id = uuid4()
            await conn.execute(f"""insert into {SCHEMA}.billing_ai_requests(id,owner_id,day,reserved_tokens)
                values (%s,%s,%s,%s)""", (request_id, owner, day, maximum))
            return request_id

    async def finish_ai(self, owner, request_id, actual):
        if actual is None:
            return  # An interrupted/unknown usage report conservatively keeps its reservation.
        async with scoped(self.pool, owner) as conn:
            row = await one(conn, f"""update {SCHEMA}.billing_ai_requests set finished=true
                where id=%s and not finished returning day,reserved_tokens""", (request_id,))
            if row:
                charged = min(row["reserved_tokens"], max(0, actual))
                await conn.execute(f"""update {SCHEMA}.billing_ai_usage set output_tokens=output_tokens-%s+%s
                    where day=%s""", (row["reserved_tokens"], charged, row["day"]))


class ManagedAdapter(Adapter):
    def __init__(self, *args, billing, owner):
        super().__init__(*args)
        self.billing, self.owner = billing, owner

    async def stream(self, system, messages, maximum=2400, json_output=False):
        settings = self.billing.settings
        if not self.model.vision and any(message.images for message in messages):
            raise AppError(422, "vision_unavailable", "This model does not support images.")
        if (len(system) + sum(len(message.text) for message in messages) > settings.pro_max_input_chars
                or sum(len(image.data) for message in messages for image in message.images) > 8 * 1024**2):
            raise AppError(422, "pro_context_limit", "Use a smaller selection of study material for this Pro request.")
        maximum = min(maximum, settings.pro_max_output_tokens)
        request_id = await self.billing.reserve_ai(self.owner, maximum)
        actual = None
        try:
            async for delta in super().stream(system, messages, maximum, json_output):
                if delta.usage and "output_tokens" in delta.usage:
                    actual = delta.usage["output_tokens"]
                yield delta
        finally:
            try:
                await self.billing.finish_ai(self.owner, request_id, actual)
            except (psycopg.Error, PoolTimeout):
                # The up-front reservation remains charged if reconciliation fails.
                log.warning(json.dumps({"event": "managed_usage_reconciliation_failed"}))


def billing_routes(auth):
    router = APIRouter(prefix="/v1/billing", route_class=SmallRequests, tags=["Billing"])
    Identity = Annotated[tuple[Profile, str], Depends(auth)]

    @router.get("/status")
    async def status(request: Request, identity: Identity):
        return await request.app.state.billing.status(identity[0].id)

    @router.post("/checkout")
    async def checkout(request: Request, identity: Identity):
        return await request.app.state.billing.checkout(identity[0])

    @router.post("/portal")
    async def portal(request: Request, identity: Identity):
        return await request.app.state.billing.portal(identity[0].id)

    @router.put("/access")
    async def access(body: AccessInput, request: Request, identity: Identity):
        service = request.app.state.billing
        if not service.enabled:
            raise unavailable()
        async with scoped(service.pool, identity[0].id) as conn:
            if body.access_mode == "pro" and not await service.entitled(conn):
                raise AppError(402, "pro_required", "An active Pro subscription is required.")
            await conn.execute(f"""insert into {SCHEMA}.billing_preferences(owner_id,access_mode) values (%s,%s)
                on conflict(owner_id) do update set access_mode=excluded.access_mode""", (identity[0].id, body.access_mode))
        return await service.status(identity[0].id)

    @router.post("/webhook")
    async def webhook(request: Request):
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 256 * 1024:
                raise AppError(413, "request_too_large", "The webhook exceeds the allowed size.")
            raw.extend(chunk)
        return await request.app.state.billing.webhook(bytes(raw), dict(request.headers))

    return router
