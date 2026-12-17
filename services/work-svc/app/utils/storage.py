"""MinIO (S3) object storage for attachments and artifacts.

Uploads are content-addressed (`{ws}/blobs/{sha256}`, R78): the same bytes are stored once per workspace.
Other services read an object only through a short presigned URL (`files.url` RPC), never with these keys.
"""

import io
from datetime import timedelta
from functools import lru_cache

lazy from minio import Minio
lazy from minio.error import S3Error

from ..config import settings


class Storage:
    def __init__(self) -> None:
        s = settings()
        self.bucket = s.minio_bucket
        self.client = Minio(
            s.minio_endpoint, access_key=s.minio_access_key, secret_key=s.minio_secret_key, secure=False
        )

    def ensure_bucket(self) -> None:
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    def put_object(self, key: str, data, length: int, content_type: str) -> None:
        self.client.put_object(self.bucket, key, data, length, content_type=content_type)

    def put_if_absent(self, key: str, data: bytes, content_type: str) -> bool:
        """Store `data` under `key` unless an object is already there. True when it was written."""
        try:
            self.client.stat_object(self.bucket, key)
            return False
        except S3Error:
            self.client.put_object(self.bucket, key, io.BytesIO(data), len(data), content_type=content_type)
            return True

    def remove(self, key: str) -> None:
        self.client.remove_object(self.bucket, key)

    def url(self, key: str, seconds: int = 300) -> str:
        return self.client.presigned_get_object(self.bucket, key, expires=timedelta(seconds=seconds))

    def get_object(self, key: str) -> bytes:
        r = self.client.get_object(self.bucket, key)
        try:
            return r.read()
        finally:
            r.close()
            r.release_conn()


@lru_cache
def storage() -> Storage:
    return Storage()
