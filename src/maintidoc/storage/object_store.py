"""Object storage adapters (MinIO default + Local fallback with signed URLs)."""

from __future__ import annotations

import hashlib
import hmac
import io
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode

from minio import Minio

from maintidoc.config import Settings


class MinioObjectStore:
    """MinIO object store adapter implementing ObjectStore protocol."""

    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.minio_bucket
        self.client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )
        self._bucket_checked = False

    def _ensure_bucket(self) -> None:
        if self._bucket_checked:
            return
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)
        self._bucket_checked = True

    def put_bytes(
        self,
        object_key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> str:
        self._ensure_bucket()
        self.client.put_object(
            self.bucket,
            object_key,
            io.BytesIO(data),
            length=len(data),
            content_type=content_type,
        )
        return object_key

    def get_bytes(self, object_key: str) -> bytes:
        self._ensure_bucket()
        resp = self.client.get_object(self.bucket, object_key)
        try:
            return resp.read()
        finally:
            resp.close()
            resp.release_conn()

    def delete_prefix(self, prefix: str) -> int:
        self._ensure_bucket()
        objects = list(self.client.list_objects(self.bucket, prefix=prefix, recursive=True))
        for obj in objects:
            self.client.remove_object(self.bucket, obj.object_name)
        return len(objects)

    def get_signed_url(self, object_key: str, expires_seconds: int = 300) -> str:
        self._ensure_bucket()
        return self.client.presigned_get_object(
            self.bucket,
            object_key,
            expires=timedelta(seconds=expires_seconds),
        )

    def health_check(self) -> bool:
        try:
            self.client.list_buckets()
            return True
        except Exception:
            return False


class LocalObjectStore:
    """Filesystem-backed ObjectStore for offline tests and lightweight local dev."""

    def __init__(self, root_dir: Path, signing_secret: str = "local-dev-secret") -> None:
        self.root_dir = Path(root_dir)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.signing_secret = signing_secret.encode("utf-8")

    def _resolve(self, object_key: str) -> Path:
        clean_key = object_key.lstrip("/").replace("..", "")
        target = (self.root_dir / clean_key).resolve()
        if not str(target).startswith(str(self.root_dir.resolve())):
            raise ValueError(f"Invalid object key: {object_key}")
        return target

    def put_bytes(
        self,
        object_key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> str:
        target = self._resolve(object_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return object_key

    def get_bytes(self, object_key: str) -> bytes:
        target = self._resolve(object_key)
        if not target.exists():
            raise FileNotFoundError(f"Object not found: {object_key}")
        return target.read_bytes()

    def delete_prefix(self, prefix: str) -> int:
        clean = prefix.lstrip("/").replace("..", "")
        count = 0
        for p in list(self.root_dir.rglob("*")):
            if p.is_file():
                rel = p.relative_to(self.root_dir).as_posix()
                if rel.startswith(clean):
                    p.unlink()
                    count += 1
        return count

    def get_signed_url(self, object_key: str, expires_seconds: int = 300) -> str:
        exp = int(time.time()) + expires_seconds
        msg = f"{object_key}:{exp}".encode()
        sig = hmac.new(self.signing_secret, msg, hashlib.sha256).hexdigest()
        params = urlencode({"key": object_key, "exp": exp, "sig": sig})
        return f"/api/v1/documents/blob?{params}"

    def verify_signed_params(self, object_key: str, exp: int, sig: str) -> bool:
        if int(time.time()) > exp:
            return False
        msg = f"{object_key}:{exp}".encode()
        expected = hmac.new(self.signing_secret, msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)

    def health_check(self) -> bool:
        return self.root_dir.exists()
