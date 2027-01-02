import asyncio
import base64
import binascii
import json
import os
import re
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, SecretStr, StringConstraints

from .ai import Adapter, MODELS, NAMES, Message, Provider, model_for
from .billing import ManagedAdapter
from .database import many, one, scoped
from .errors import AppError
from .knowledge.providers import ProviderError
from .knowledge.routes import SmallRequests
from .models import Payload, Profile

KEYS = "ai_buddy_private.ai_credentials"
DEFAULTS = "ai_buddy_private.ai_defaults"
METADATA = "provider, model, suffix, validated_at, invalid"
ModelName = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")]


class KeyInput(Payload):
    model: ModelName
    key: SecretStr = Field(min_length=8, max_length=1024)


class ModelInput(Payload):
    model: ModelName


class ModelListInput(Payload):
    key: SecretStr | None = Field(default=None, min_length=8, max_length=1024)


class DefaultInput(Payload):
    provider: Provider


def unavailable() -> AppError:
    return AppError(503, "credential_store_unavailable", "The secure AI connection store is temporarily unavailable.")


def not_connected() -> AppError:
    return AppError(409, "byok_required", "Connect an AI provider in Settings to continue.")


class Keyring:
    def __init__(self, current: SecretStr | None, version: int, previous: dict[int, SecretStr]):
        def decode(value: SecretStr) -> AESGCM:
            try:
                raw = base64.b64decode(value.get_secret_value(), altchars=b"-_", validate=True)
                if len(raw) != 32:
                    raise ValueError
                return AESGCM(raw)
            except (ValueError, binascii.Error):
                raise ValueError("BYOK encryption secrets must be URL-safe base64-encoded 32-byte values.") from None

        if version in previous or any(old < 1 or old >= version for old in previous):
            raise ValueError("Previous BYOK key versions must be positive and lower than the current version.")
        self.keys = {old: decode(value) for old, value in previous.items()}
        if current:
            self.keys[version] = decode(current)
        self.version = version

    @staticmethod
    def aad(owner: UUID, provider: Provider, version: int) -> bytes:
        return f"lockin/byok/{version}/{owner}/{provider}".encode()

    def encrypt(self, owner: UUID, provider: Provider, key: str):
        cipher = self.keys.get(self.version)
        if cipher is None:
            raise unavailable()
        nonce = os.urandom(12)
        return self.version, nonce, cipher.encrypt(nonce, key.encode(), self.aad(owner, provider, self.version))

    def decrypt(self, owner: UUID, row: dict) -> str:
        version = row["key_version"]
        try:
            return self.keys[version].decrypt(row["nonce"], row["ciphertext"],
                                              self.aad(owner, row["provider"], version)).decode()
        except (KeyError, InvalidTag, ValueError):
            raise unavailable() from None


class Credentials:
    def __init__(self, pool, client, settings, billing=None):
        self.pool = pool
        self.client = client
        self.keyring = Keyring(settings.byok_encryption_key, settings.byok_key_version, settings.byok_previous_keys)
        self.slots = asyncio.Semaphore(4)
        self.active_owners: set[UUID] = set()
        self.billing = billing
        self.settings = settings

    @asynccontextmanager
    async def slot(self, owner: UUID):
        if self.slots.locked() or owner in self.active_owners:
            raise AppError(429, "ai_busy", "An AI request is already running. Try again shortly.")
        self.active_owners.add(owner)
        try:
            async with self.slots:
                yield
        finally:
            self.active_owners.discard(owner)

    async def info(self, owner):
        async with scoped(self.pool, owner) as conn:
            rows = await many(conn, f"select {METADATA} from {KEYS} order by provider")
            selected = await one(conn, f"select provider from {DEFAULTS}")
            try:
                mode = await self.billing.mode(conn) if self.billing else "byok"
            except AppError as exc:
                if exc.code not in {"pro_required", "managed_unavailable"}:
                    raise
                mode = "byok"
            managed = bool(await self.billing.entitled(conn)) if self.billing else False
        return {
            "catalog": [{"id": provider, "name": NAMES[provider], "models": [
                *models, *[model_for(provider, row["model"]) for row in rows
                           if row["provider"] == provider and row["model"] not in {model.id for model in models}],
            ]} for provider, models in MODELS.items()],
            "connections": [{"provider": row["provider"], "model": row["model"], "masked": "••••" + row["suffix"],
                             "validated_at": row["validated_at"], "status": "invalid" if row["invalid"] else "connected"}
                            for row in rows],
            "default_provider": selected["provider"] if selected else None,
            "access_mode": mode,
            "managed": {"active": managed, "provider": "openai", "model": self.settings.pro_ai_model,
                        "vision": model_for("openai", self.settings.pro_ai_model).vision},
        }

    async def selection(self, conn, provider=None, model=None):
        if self.billing and await self.billing.mode(conn) == "pro":
            if provider not in {None, "openai"} or model not in {None, self.settings.pro_ai_model}:
                raise AppError(422, "managed_model_unavailable", "Choose the included Pro model, or switch to your own API key in Settings.")
            return "openai", self.settings.pro_ai_model
        row = await one(conn, f"""select c.{METADATA.replace(", ", ", c.")} from {KEYS} c
            where c.provider = coalesce(%s, (select provider from {DEFAULTS}))""", (provider,))
        if not row:
            raise not_connected()
        if row["invalid"]:
            raise AppError(401, "provider_key_rejected", "Replace or revalidate this provider's API key in Settings.")
        return row["provider"], model_for(row["provider"], model or row["model"]).id

    @asynccontextmanager
    async def use(self, owner, provider=None, model=None):
        row = None
        async with scoped(self.pool, owner) as conn:
            provider, model = await self.selection(conn, provider, model)
            managed = self.billing and await self.billing.mode(conn) == "pro"
            if managed:
                key = self.settings.openai_api_key.get_secret_value()
            else:
                row = await one(conn, f"select * from {KEYS} where provider = %s", (provider,))
                if not row:
                    raise not_connected()
                key = self.keyring.decrypt(owner, row)
        try:
            if managed:
                yield ManagedAdapter(self.client, provider, model_for(provider, model), key, billing=self.billing, owner=owner)
            else:
                yield Adapter(self.client, provider, model_for(provider, model), key)
        except AppError as exc:
            if exc.code == "provider_key_rejected" and row is not None:
                async with scoped(self.pool, owner) as conn:
                    await conn.execute(f"update {KEYS} set invalid = true where provider = %s and nonce = %s",
                                       (provider, row["nonce"]))
            raise

    async def structured(self, owner, instructions, schema, data, tokens, provider=None, model=None, images=()):
        try:
            async with self.slot(owner), self.use(owner, provider, model) as adapter:
                prompt = instructions + "\nReturn only valid JSON conforming to this schema:\n" + json.dumps(
                    schema.model_json_schema(), ensure_ascii=False
                )
                text, stats = await adapter.complete(prompt, [Message("user", json.dumps(data, ensure_ascii=False), images)],
                                                     tokens, json_output=True)
                clean = text.strip()
                if clean.startswith("```") and clean.endswith("```"):
                    clean = clean.split("\n", 1)[-1][:-3].strip()
                return (schema.model_validate_json(clean), adapter.model.id,
                        stats.get("input_tokens", 0), stats.get("output_tokens", 0))
        except AppError as exc:
            raise ProviderError(exc.code) from None
        except ValueError:
            raise ProviderError("provider_invalid_output") from None


def credential_routes(auth):
    router = APIRouter(prefix="/v1/ai", route_class=SmallRequests, tags=["AI credentials"])
    Identity = Annotated[tuple[Profile, str], Depends(auth)]

    @router.get("/connections")
    async def read(request: Request, identity: Identity):
        return await request.app.state.credentials.info(identity[0].id)

    @router.post("/connections/{provider}/models")
    async def models(provider: Provider, body: ModelListInput, request: Request, identity: Identity):
        store = request.app.state.credentials
        owner = identity[0].id
        async with store.slot(owner):
            if body.key is not None:
                key = valid_key(body.key)
            else:
                async with scoped(store.pool, owner) as conn:
                    row = await one(conn, f"select * from {KEYS} where provider = %s", (provider,))
                    if not row:
                        raise not_connected()
                    key = store.keyring.decrypt(owner, row)
            adapter = Adapter(store.client, provider, MODELS[provider][0], key)
            return {"models": await adapter.models()}

    @router.get("/connections/{provider}/models")
    async def saved_models(provider: Provider, request: Request, identity: Identity):
        return await models(provider, ModelListInput(), request, identity)

    @router.post("/connections/{provider}/validate")
    async def validate(provider: Provider, body: KeyInput, request: Request, identity: Identity):
        store = request.app.state.credentials
        key = valid_key(body.key)
        async with store.slot(identity[0].id):
            await Adapter(store.client, provider, model_for(provider, body.model), key).validate()
        return {"status": "validated"}

    @router.put("/connections/{provider}")
    async def save(provider: Provider, body: KeyInput, request: Request, identity: Identity):
        store = request.app.state.credentials
        owner = identity[0].id
        key = valid_key(body.key)
        encrypted = store.keyring.encrypt(owner, provider, key)
        async with store.slot(owner):
            await Adapter(store.client, provider, model_for(provider, body.model), key).validate()
            async with scoped(store.pool, owner) as conn:
                await conn.execute(f"""insert into {KEYS}
                    (owner_id, provider, model, key_version, nonce, ciphertext, suffix)
                    values (%s,%s,%s,%s,%s,%s,%s) on conflict (owner_id, provider)
                    do update set model = excluded.model, key_version = excluded.key_version,
                    nonce = excluded.nonce, ciphertext = excluded.ciphertext, suffix = excluded.suffix,
                    validated_at = now(), invalid = false""", (owner, provider, body.model, *encrypted, key[-4:]))
                await conn.execute(f"insert into {DEFAULTS} values (%s,%s) on conflict (owner_id) do nothing", (owner, provider))
        return await store.info(owner)

    @router.put("/connections/{provider}/model")
    async def change_model(provider: Provider, body: ModelInput, request: Request, identity: Identity):
        store = request.app.state.credentials
        owner = identity[0].id
        model = model_for(provider, body.model)
        async with store.slot(owner):
            async with scoped(store.pool, owner) as conn:
                row = await one(conn, f"select * from {KEYS} where provider = %s", (provider,))
                if not row:
                    raise not_connected()
                key = store.keyring.decrypt(owner, row)
            await Adapter(store.client, provider, model, key).validate()
            async with scoped(store.pool, owner) as conn:
                cursor = await conn.execute(f"""update {KEYS} set model = %s, validated_at = now(), invalid = false
                    where provider = %s and nonce = %s""", (model.id, provider, row["nonce"]))
                if not cursor.rowcount:
                    raise AppError(409, "connection_changed", "The connection changed. Refresh Settings and try again.")
        return await store.info(owner)

    @router.put("/default")
    async def default(body: DefaultInput, request: Request, identity: Identity):
        store = request.app.state.credentials
        owner = identity[0].id
        async with scoped(store.pool, owner) as conn:
            await store.selection(conn, body.provider)
            await conn.execute(f"""insert into {DEFAULTS} values (%s,%s)
                on conflict (owner_id) do update set provider = excluded.provider""", (owner, body.provider))
        return await store.info(owner)

    @router.delete("/connections/{provider}", status_code=204)
    async def remove(provider: Provider, request: Request, identity: Identity):
        store = request.app.state.credentials
        async with scoped(store.pool, identity[0].id) as conn:
            await conn.execute(f"delete from {KEYS} where provider = %s", (provider,))
        return Response(status_code=204)

    return router


def valid_key(value: SecretStr) -> str:
    key = value.get_secret_value().strip()
    if not re.fullmatch(r"[\x21-\x7e]{8,1024}", key) or not re.fullmatch(r"[A-Za-z0-9_-]{4}", key[-4:]):
        raise AppError(422, "invalid_api_key", "Enter a valid provider API key.")
    return key
