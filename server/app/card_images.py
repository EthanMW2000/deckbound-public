from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import logging
import tempfile
from collections.abc import Iterable
from pathlib import Path

import httpx
from starlette.concurrency import run_in_threadpool

from .catalog import USER_AGENT

ALLOWED_HOSTS = {"cmsassets.rgpub.io", "rifthunt.com", "static.dotgg.gg", "tcgplayer-cdn.tcgplayer.com",
                 "cards.scryfall.io", "c1.scryfall.com"}
MEDIA_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
MAX_BYTES = 8 * 1024 * 1024
MAX_DOWNLOADS = 12
WARM_CONCURRENCY = 4
_HAS_HTTP2 = importlib.util.find_spec("h2") is not None

log = logging.getLogger("deckbound-api.card_images")


class ImageUnavailable(Exception):
    pass


def source_key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


def _parse_source(source: str) -> tuple[httpx.URL, str, str]:
    try:
        url = httpx.URL(source)
    except (httpx.InvalidURL, ValueError) as exc:
        raise ImageUnavailable("Invalid image URL") from exc
    suffix = Path(url.path).suffix.lower()
    media_type = MEDIA_TYPES.get(suffix)
    if (url.scheme != "https" or url.host not in ALLOWED_HOSTS or url.userinfo
            or url.port is not None or not media_type):
        raise ImageUnavailable("Unsupported image URL")
    return url, suffix, media_type


def _write_image(path: Path, data: bytearray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            temp.write(data)
            temp.close()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


async def _download(client: httpx.AsyncClient, url: httpx.URL, media_type: str) -> bytearray:
    async with client.stream("GET", url, follow_redirects=False) as response:
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if response.status_code != 200 or content_type != media_type:
            raise ImageUnavailable("Unexpected upstream response")
        data = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
            if len(data) + len(chunk) > MAX_BYTES:
                raise ImageUnavailable("Image is too large")
            data.extend(chunk)
        if not data:
            raise ImageUnavailable("Empty image")
        return data


class CardImageCache:
    def __init__(self, directory: Path):
        self.directory = directory
        self.slots = asyncio.Semaphore(MAX_DOWNLOADS)
        self.locks = [asyncio.Lock() for _ in range(64)]
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=10,
                headers={"User-Agent": USER_AGENT},
                limits=httpx.Limits(max_connections=MAX_DOWNLOADS * 2, max_keepalive_connections=MAX_DOWNLOADS),
                http2=_HAS_HTTP2,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    def path_for(self, source: str) -> tuple[Path, httpx.URL, str]:
        url, suffix, media_type = _parse_source(source)
        return self.directory / (source_key(source) + suffix), url, media_type

    async def get(self, source: str) -> tuple[Path, str]:
        path, url, media_type = self.path_for(source)
        key = path.stem
        if not await run_in_threadpool(path.is_file):
            async with self.locks[int(key[:2], 16) % len(self.locks)]:
                if not await run_in_threadpool(path.is_file):
                    async with self.slots:
                        data = await asyncio.wait_for(_download(self._get_client(), url, media_type), timeout=20)
                        await run_in_threadpool(_write_image, path, data)
        return path, media_type

    async def warm(self, sources: Iterable[str], concurrency: int = WARM_CONCURRENCY) -> tuple[int, int]:
        """Pre-downloads uncached card art with a fixed worker pool so interactive requests stay fast."""
        pending: list[str] = []
        seen: set[str] = set()
        for source in sources:
            if not source or source in seen:
                continue
            seen.add(source)
            try:
                path, _, _ = self.path_for(source)
            except ImageUnavailable:
                continue
            if not await run_in_threadpool(path.is_file):
                pending.append(source)
        if not pending:
            return 0, 0

        total = len(pending)
        log.info("card image warm starting: %d uncached images queued", total)
        idx = 0
        downloaded = 0
        failed = 0
        consecutive_failures = 0

        async def worker() -> None:
            nonlocal idx, downloaded, failed, consecutive_failures
            while True:
                if idx >= total:
                    return
                src = pending[idx]
                idx += 1
                try:
                    await self.get(src)
                    downloaded += 1
                    consecutive_failures = 0
                    if downloaded % 2500 == 0:
                        log.info("card image warm progress: %d/%d downloaded (%d failed)", downloaded, total, failed)
                except (ImageUnavailable, httpx.HTTPError, TimeoutError, OSError):
                    failed += 1
                    consecutive_failures += 1
                    if consecutive_failures >= 8:
                        await asyncio.sleep(min(10.0, 0.5 * consecutive_failures))

        workers = [asyncio.create_task(worker()) for _ in range(max(1, min(concurrency, total)))]
        await asyncio.gather(*workers)
        log.info("card image warm finished: %d downloaded, %d failed (%d queued)", downloaded, failed, total)
        return downloaded, failed
