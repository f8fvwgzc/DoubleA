"""MinIO (S3) object storage for issue attachments."""
from functools import lru_cache

from minio import Minio

from .config import settings


class Storage:
    def __init__(self) -> None:
        s = settings()
        self.bucket = s.minio_bucket
        self.client = Minio(s.minio_endpoint, access_key=s.minio_access_key, secret_key=s.minio_secret_key, secure=False)

    def ensure_bucket(self) -> None:
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    def put_object(self, key: str, data, length: int, content_type: str) -> None:
        self.client.put_object(self.bucket, key, data, length, content_type=content_type)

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
