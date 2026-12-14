"""Source connectors. Add one by implementing `Connector.fetch` and registering it in bootstrap.py."""

import mimetypes
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import httpx

from kb.application.ports import RawDocument

MAX_BYTES = 20 * 1024 * 1024


class FilesystemConnector:
    """Files under `path` matching `glob` (default **/*.md). The URI is the path relative to `path`."""

    def __init__(self, root: Path = Path()) -> None:
        self._root = root.resolve()

    def fetch(self, options: Mapping[str, Any]) -> Iterator[RawDocument]:
        base = (self._root / str(options.get("path", "."))).resolve()
        if not base.is_relative_to(self._root):
            raise ValueError(f"source path {base} is outside the working directory")
        if not base.is_dir():
            # An empty listing would make the sync delete every document of the source.
            raise FileNotFoundError(f"source path {base} does not exist")
        for file in sorted(base.glob(str(options.get("glob", "**/*.md")))):
            if not file.is_file() or file.stat().st_size > MAX_BYTES:
                continue
            media_type = mimetypes.guess_type(file.name)[0] or "text/plain"
            yield RawDocument(file.relative_to(base).as_posix(), media_type, file.read_bytes())


class HttpConnector:
    """A fixed list of URLs (`urls`). Only http(s); redirects are followed within the same host."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=30.0, follow_redirects=False, headers={"User-Agent": "kb-ingest"})

    def fetch(self, options: Mapping[str, Any]) -> Iterator[RawDocument]:
        for item in options.get("urls", []):
            url = str(item)
            if not url.startswith(("https://", "http://")):
                raise ValueError(f"only http(s) URLs are allowed: {url}")
            response = self._client.get(url)
            response.raise_for_status()
            if len(response.content) > MAX_BYTES:
                continue
            media_type = response.headers.get("content-type", "text/html").split(";")[0].strip()
            yield RawDocument(url, media_type, response.content)
