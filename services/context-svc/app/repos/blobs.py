"""Content-addressed file store in MinIO: `blobs/<sha256>`. Same content is stored once (R28)."""

import asyncio
import io
import logging
from functools import lru_cache

lazy from minio import Minio
lazy from minio.error import S3Error

from ..config import section

log = logging.getLogger("blobs")


class Blobs:
    def __init__(self):
        c = section("code").get("blobs") or {}
        self.bucket = c.get("bucket") or "doublea-code"
        self.client = Minio(
            c["endpoint"], access_key=c.get("access_key"), secret_key=c.get("secret_key"), secure=False
        )
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    @staticmethod
    def key(sha: str) -> str:
        return f"blobs/{sha}"

    def _put(self, sha: str, data: bytes) -> str:
        key = self.key(sha)
        try:
            self.client.stat_object(self.bucket, key)
        except S3Error:
            self.client.put_object(self.bucket, key, io.BytesIO(data), len(data), content_type="text/plain")
        return key

    async def put(self, sha: str, data: bytes) -> str:
        return await asyncio.to_thread(self._put, sha, data)

    def _get(self, key: str) -> bytes:
        r = self.client.get_object(self.bucket, key)
        try:
            return r.read()
        finally:
            r.close()
            r.release_conn()

    async def get(self, key: str) -> bytes:
        return await asyncio.to_thread(self._get, key)


@lru_cache
def _cached() -> Blobs:
    return Blobs()


def blobs() -> Blobs | None:
    """None when MinIO is not configured or reachable: indexing still works, file text comes from chunks."""
    try:
        return _cached()
    except Exception as e:  # noqa: BLE001
        log.warning("blob store unavailable: %s", e)
        _cached.cache_clear()
        return None
