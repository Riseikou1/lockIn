import asyncio
import json
import logging
from typing import AsyncIterator, BinaryIO
from urllib.parse import urlencode, urlsplit

import httpx
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from .config import BUCKET, Settings
from .errors import AppError, StorageError
from .models import Download, Profile
from .validation import ValidatedFile

log = logging.getLogger("uvicorn.error")


def log_storage_failure(response: httpx.Response, method: str) -> None:
    detail = {}
    try:
        body = response.json()
        code = body.get("code")
        status = str(body.get("statusCode", ""))
        if isinstance(code, str) and code in {"AccessDenied", "InvalidJWT", "InvalidRequest", "BucketNotFound", "NoSuchBucket",
                    "NoSuchKey", "EntityTooLarge", "InvalidSignature", "ResourceAlreadyExists"}:
            detail["storage_code"] = code
        if status.isdecimal() and len(status) == 3:
            detail["storage_status"] = int(status)
    except (ValueError, AttributeError):
        pass
    log.warning(json.dumps({"event": "storage_request_failed", "method": method,
                            "status": response.status_code,
                            "storage_request_id": response.headers.get("sb-request-id"), **detail}))


def object_missing(response: httpx.Response) -> bool:
    if response.status_code not in {400, 404}:
        return False
    try:
        error = response.json()
        return error.get("code") == "NoSuchKey" or (
            str(error.get("statusCode")) == "404" and error.get("error") in {"not_found", "Object not found"}
        )
    except (ValueError, AttributeError):
        return False


def storage_headers(key: str) -> dict[str, str]:
    # Opaque API keys are resolved by the gateway, not parsed as JWTs by Storage.
    headers = {"apikey": key}
    if not key.startswith(("sb_secret_", "sb_publishable_")):
        headers["Authorization"] = f"Bearer {key}"
    return headers


class Supabase:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.client = client
        self.public_key = settings.supabase_public_key.get_secret_value()
        self.write_headers = storage_headers(settings.supabase_storage_key.get_secret_value())
        self.upload_ready_until = 0
        self.upload_ready_lock = asyncio.Lock()

    async def ensure_upload_ready(self) -> None:
        """Fail before reserving a file when the server cannot access Storage."""
        async with self.upload_ready_lock:
            now = asyncio.get_running_loop().time()
            if self.upload_ready_until > now:
                return
            try:
                response = await self.storage("GET", f"/bucket/{BUCKET}")
                if response.json().get("public") is not False:
                    raise StorageError
            except (StorageError, ValueError, AttributeError):
                raise AppError(503, "uploads_unavailable", "File uploads are currently unavailable. Please contact support.") from None
            self.upload_ready_until = now + 60

    def user_headers(self, token: str) -> dict[str, str]:
        return {"apikey": self.public_key, "Authorization": f"Bearer {token}"}

    async def profile(self, token: str) -> Profile:
        try:
            response = await self.client.get("/auth/v1/user", headers=self.user_headers(token))
            if response.status_code in {400, 401, 403, 404}:
                raise AppError(401, "unauthorized", "Sign in again to continue.")
            response.raise_for_status()
            body = response.json()
            if body.get("role") != "authenticated" or body.get("is_anonymous"):
                raise AppError(401, "unauthorized", "Sign in to continue.")
            return Profile(id=body["id"], email=body.get("email"), provider=body.get("app_metadata", {}).get("provider"))
        except (httpx.HTTPError, ValueError, KeyError, AttributeError, ValidationError):
            raise AppError(503, "auth_unavailable", "Sign-in verification is temporarily unavailable.") from None

    async def storage(self, method: str, path: str, *, allowed: tuple[int, ...] = (),
                      headers: dict | None = None, **kwargs) -> httpx.Response:
        try:
            response = await self.client.request(method, f"/storage/v1{path}",
                                                 headers=self.write_headers if headers is None else headers, **kwargs)
            if not response.is_success and response.status_code not in allowed:
                log_storage_failure(response, method)
                raise StorageError
            return response
        except httpx.HTTPError:
            raise StorageError from None

    async def write(self, key: str, source: BinaryIO, upload: ValidatedFile) -> None:
        async def body() -> AsyncIterator[bytes]:
            while chunk := await run_in_threadpool(source.read, 1024 * 256):
                yield chunk

        response = await self.storage("POST", f"/object/{BUCKET}/{key}", headers={
            **self.write_headers, "content-type": upload.media_type,
            "content-length": str(upload.size), "x-upsert": "false",
        }, content=body(), allowed=(400, 409))
        if not response.is_success:
            # Storage has used both 400 and 409 for immutable-object conflicts.
            try:
                detail = response.json()
                if str(detail.get("statusCode")) != "409" and detail.get("error") not in {"Duplicate", "ResourceAlreadyExists"}:
                    log_storage_failure(response, "POST")
                    raise StorageError
            except (ValueError, AttributeError):
                log_storage_failure(response, "POST")
                raise StorageError from None
        if not await self.exists_verified(key, upload):
            raise StorageError

    async def exists_verified(self, key: str, upload: ValidatedFile) -> bool:
        response = await self.storage("GET", f"/object/info/{BUCKET}/{key}", allowed=(400, 404))
        if object_missing(response) or response.status_code == 404:
            return False
        if not response.is_success:
            log_storage_failure(response, "GET")
            raise StorageError
        try:
            info = response.json()
            content_type = info.get("content_type", info.get("contentType", ""))
            if int(info["size"]) != upload.size or content_type.split(";")[0] != upload.media_type:
                raise StorageError
        except (ValueError, KeyError, AttributeError, TypeError):
            raise StorageError from None
        return True

    async def remove(self, key: str) -> None:
        response = await self.storage("DELETE", f"/object/{BUCKET}", json={"prefixes": [key]}, allowed=(400, 404))
        if object_missing(response):
            return
        if not response.is_success:
            log_storage_failure(response, "DELETE")
            raise StorageError
        state = await self.storage("GET", f"/object/info/{BUCKET}/{key}", allowed=(400, 404))
        if state.status_code == 404 or object_missing(state):
            return
        raise StorageError

    async def signed_download(self, token: str, key: str, name: str) -> Download:
        seconds = self.settings.download_ttl_seconds
        response = await self.storage("POST", f"/object/sign/{BUCKET}/{key}",
                                      headers=self.user_headers(token), json={"expiresIn": seconds},
                                      allowed=(400, 403, 404))
        if not response.is_success:
            raise AppError(404, "file_unavailable", "This file is no longer available for download.")
        try:
            path = urlsplit(response.json()["signedURL"])
            if path.scheme or path.netloc or path.path != f"/object/sign/{BUCKET}/{key}" or not path.query or path.fragment:
                raise StorageError
        except (json.JSONDecodeError, KeyError, ValueError, TypeError):
            raise StorageError from None
        suffix = urlencode({"download": name})
        return Download(url=f"{self.settings.supabase_url}/storage/v1{path.path}?{path.query}&{suffix}", expires_in=seconds)
