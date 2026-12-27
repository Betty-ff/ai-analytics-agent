"""对象存储与本地产物统一抽象（ArtifactStore 协议：Local FS <-> S3/MinIO）。

支持通过环境变量 ``STORAGE_BACKEND=local|s3`` 无缝切换：
- ``LocalArtifactStore``：面向开发/CI 与单机部署，直接读写 ``storage/workspaces/`` 并做路径穿越防护；
- ``S3ArtifactStore``：面向容器集群与生产部署，通过 boto3 对接 MinIO/S3，
  并针对 ``sql_guard``（必须本地只读文件 URI ``mode=ro``）与 AutoML 维护受
  ``version_hash`` 精确索引的本地只读缓存（原子下载 + ``os.replace()`` + LRU 上限淘汰）。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from app import config


@runtime_checkable
class ArtifactStore(Protocol):
    """租户产物存储协议。"""

    def put_file(self, key: str, local_path: str | Path) -> str: ...
    def get_file(self, key: str, local_path: str | Path) -> Path: ...
    def exists(self, key: str) -> bool: ...
    def prefix_size(self, prefix: str) -> int: ...
    def delete_prefix(self, prefix: str) -> int: ...
    def resolve_local_file(
        self,
        key: str,
        *,
        workspace_id: str = "",
        dataset_id: str = "",
        version_hash: str = "",
    ) -> Path: ...
    def health_check(self) -> dict[str, Any]: ...


def _normalize_key(key: str) -> str:
    cleaned = str(key or "").replace("\\", "/").lstrip("/")
    parts = [p for p in cleaned.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise ValueError(f"非法的存储键: {key!r}")
    return "/".join(parts)


class LocalArtifactStore:
    """本地受控根目录产物存储（默认 storage/workspaces/）。"""

    def __init__(self, root: str | Path | None = None) -> None:
        base = Path(root) if root is not None else Path(config.TENANT_WORKSPACES_ROOT)
        self.root = base.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        norm = _normalize_key(key)
        target = (self.root / norm).resolve()
        try:
            target.relative_to(self.root)
        except ValueError as exc:
            raise PermissionError(f"检测到越界存储键访问: {key!r}") from exc
        return target

    def put_file(self, key: str, local_path: str | Path) -> str:
        src = Path(local_path).resolve()
        dst = self._resolve(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src != dst:
            shutil.copy2(src, dst)
        return _normalize_key(key)

    def get_file(self, key: str, local_path: str | Path) -> Path:
        src = self._resolve(key)
        if not src.exists():
            raise FileNotFoundError(f"对象不存在: {key}")
        dst = Path(local_path).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src != dst:
            shutil.copy2(src, dst)
        return dst

    def exists(self, key: str) -> bool:
        try:
            return self._resolve(key).exists()
        except (ValueError, PermissionError):
            return False

    def prefix_size(self, prefix: str) -> int:
        try:
            target = self._resolve(prefix)
        except (ValueError, PermissionError):
            return 0
        if not target.exists():
            return 0
        if target.is_file():
            return target.stat().st_size
        total = 0
        for p in target.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
        return total

    def delete_prefix(self, prefix: str) -> int:
        try:
            target = self._resolve(prefix)
        except (ValueError, PermissionError):
            return 0
        if not target.exists():
            return 0
        if target.is_file():
            target.unlink(missing_ok=True)
            return 1
        count = sum(1 for p in target.rglob("*") if p.is_file())
        shutil.rmtree(target, ignore_errors=True)
        return count

    def resolve_local_file(
        self,
        key: str,
        *,
        workspace_id: str = "",
        dataset_id: str = "",
        version_hash: str = "",
    ) -> Path:
        target = self._resolve(key)
        if not target.exists():
            raise FileNotFoundError(f"对象不存在: {key}")
        return target

    def health_check(self) -> dict[str, Any]:
        ok = self.root.exists() and os.access(self.root, os.W_OK)
        return {"backend": "local", "ok": ok, "root": str(self.root)}


class S3ArtifactStore:
    """S3 / MinIO 对象存储 + version_hash 精确索引的本地只读缓存。"""

    def __init__(
        self,
        *,
        bucket: str | None = None,
        endpoint_url: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        region: str | None = None,
        cache_root: str | Path | None = None,
        cache_max_mb: int | None = None,
        s3_client: Any = None,
    ) -> None:
        self.bucket = bucket or os.environ.get("S3_BUCKET", "analytics-artifacts")
        self.endpoint_url = endpoint_url or os.environ.get("S3_ENDPOINT_URL") or None
        self.access_key = access_key or os.environ.get("S3_ACCESS_KEY", "")
        self.secret_key = secret_key or os.environ.get("S3_SECRET_KEY", "")
        self.region = region or os.environ.get("S3_REGION", "us-east-1")
        default_cache = Path(os.environ.get("STORAGE_ROOT", config.STORAGE_ROOT)) / "cache"
        self.cache_root = Path(cache_root) if cache_root is not None else default_cache
        self.cache_root.mkdir(parents=True, exist_ok=True)
        self.cache_max_bytes = int(
            (cache_max_mb if cache_max_mb is not None else config.ARTIFACT_CACHE_MAX_MB) * 1024 * 1024
        )
        self._client = s3_client
        self._cache_lock = threading.Lock()

    def _get_client(self):
        if self._client is not None:
            return self._client
        import boto3

        self._client = boto3.client(
            "s3",
            endpoint_url=self.endpoint_url,
            aws_access_key_id=self.access_key or None,
            aws_secret_access_key=self.secret_key or None,
            region_name=self.region,
        )
        return self._client

    def put_file(self, key: str, local_path: str | Path) -> str:
        norm = _normalize_key(key)
        client = self._get_client()
        client.upload_file(str(Path(local_path).resolve()), self.bucket, norm)
        return norm

    def get_file(self, key: str, local_path: str | Path) -> Path:
        norm = _normalize_key(key)
        dst = Path(local_path).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        client = self._get_client()
        fd, tmp_name = tempfile.mkstemp(prefix=".s3dl_", dir=str(dst.parent))
        os.close(fd)
        try:
            client.download_file(self.bucket, norm, tmp_name)
            os.replace(tmp_name, dst)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return dst

    def exists(self, key: str) -> bool:
        norm = _normalize_key(key)
        client = self._get_client()
        try:
            client.head_object(Bucket=self.bucket, Key=norm)
            return True
        except Exception:
            return False

    def prefix_size(self, prefix: str) -> int:
        norm = _normalize_key(prefix)
        client = self._get_client()
        total = 0
        resp = client.list_objects_v2(Bucket=self.bucket, Prefix=norm)
        for obj in resp.get("Contents", []) or []:
            total += int(obj.get("Size", 0) or 0)
        return total

    def delete_prefix(self, prefix: str) -> int:
        norm = _normalize_key(prefix)
        client = self._get_client()
        resp = client.list_objects_v2(Bucket=self.bucket, Prefix=norm)
        objs = resp.get("Contents", []) or []
        if not objs:
            return 0
        keys = [{"Key": o["Key"]} for o in objs]
        client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys})
        return len(keys)

    def _evict_cache_if_needed(self) -> None:
        if self.cache_max_bytes <= 0:
            return
        files = []
        total = 0
        for p in self.cache_root.rglob("*"):
            if p.is_file() and not p.name.startswith(".s3dl_"):
                try:
                    st = p.stat()
                    total += st.st_size
                    files.append((st.st_atime, st.st_size, p))
                except OSError:
                    pass
        if total <= self.cache_max_bytes:
            return
        files.sort(key=lambda item: item[0])
        for _atime, sz, p in files:
            if total <= self.cache_max_bytes:
                break
            try:
                p.unlink(missing_ok=True)
                total -= sz
            except OSError:
                pass

    def resolve_local_file(
        self,
        key: str,
        *,
        workspace_id: str = "",
        dataset_id: str = "",
        version_hash: str = "",
    ) -> Path:
        """按 version_hash 精确索引本地只读缓存（原子下载 + os.replace + LRU 淘汰）。"""
        norm = _normalize_key(key)
        filename = Path(norm).name
        if workspace_id and dataset_id and version_hash:
            cache_path = (
                self.cache_root / workspace_id / dataset_id / version_hash / filename
            ).resolve()
        else:
            cache_path = (self.cache_root / norm).resolve()
        try:
            cache_path.relative_to(self.cache_root.resolve())
        except ValueError as exc:
            raise PermissionError("缓存路径越界") from exc

        with self._cache_lock:
            if cache_path.exists():
                now = time.time()
                try:
                    os.utime(cache_path, (now, now))
                except OSError:
                    pass
                return cache_path
            self.get_file(norm, cache_path)
            self._evict_cache_if_needed()
            return cache_path

    def health_check(self) -> dict[str, Any]:
        try:
            self._get_client().head_bucket(Bucket=self.bucket)
            return {"backend": "s3", "ok": True, "bucket": self.bucket, "endpoint": self.endpoint_url}
        except Exception as exc:
            return {"backend": "s3", "ok": False, "bucket": self.bucket, "error": str(exc)}


def create_artifact_store(
    *,
    backend: str | None = None,
    local_root: str | Path | None = None,
    **kwargs: Any,
) -> ArtifactStore:
    """根据 STORAGE_BACKEND 环境变量构造 ArtifactStore 实例。"""
    resolved = (backend or os.environ.get("STORAGE_BACKEND", config.STORAGE_BACKEND)).strip().lower()
    if resolved == "s3":
        return S3ArtifactStore(**kwargs)
    return LocalArtifactStore(root=local_root)
