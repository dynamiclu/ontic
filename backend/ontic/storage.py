"""对象存储抽象：本地磁盘（dev）起步，生产切 S3 兼容（MinIO/OSS/COS）。

`documents.storage_key` 存对象路径；原始文件不落关系库。当前只实现本地驱动，
接口预留 `read`/`exists`/`delete`，后续 S3 驱动实现同一接口即可替换。
"""

from __future__ import annotations

import os

from ontic.config import get_settings


class StorageBackend:
    async def save(self, key: str, data: bytes) -> None:
        raise NotImplementedError

    async def read(self, key: str) -> bytes:
        raise NotImplementedError

    async def exists(self, key: str) -> bool:
        raise NotImplementedError

    async def delete(self, key: str) -> None:
        raise NotImplementedError


class LocalStorageBackend(StorageBackend):
    def __init__(self, base_dir: str) -> None:
        self.base_dir = base_dir

    def _path(self, key: str) -> str:
        # 防止路径穿越：key 里不允许出现 ..
        safe = key.replace("..", "").lstrip("/")
        return os.path.join(self.base_dir, safe)

    async def save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        os.makedirs(os.path.dirname(path) or self.base_dir, exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    async def read(self, key: str) -> bytes:
        with open(self._path(key), "rb") as f:
            return f.read()

    async def exists(self, key: str) -> bool:
        return os.path.exists(self._path(key))

    async def delete(self, key: str) -> None:
        path = self._path(key)
        if os.path.exists(path):
            os.remove(path)


_backend: StorageBackend | None = None


def get_storage() -> StorageBackend:
    global _backend
    if _backend is None:
        settings = get_settings()
        if settings.storage_driver == "local":
            _backend = LocalStorageBackend(settings.storage_path)
        else:
            raise RuntimeError(f"不支持的 storage_driver: {settings.storage_driver}")
    return _backend


def set_storage_backend(backend: StorageBackend) -> None:
    """注入存储后端（测试用临时目录 / 未来切 S3 驱动）。"""
    global _backend
    _backend = backend
