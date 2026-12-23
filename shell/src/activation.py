"""Build a new revision in isolation. Publish only after all inputs have passed."""

import asyncio
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from aiohttp import ClientSession
from pydantic import TypeAdapter

from .documents import Renderer, Revision
from .workspace import Application, Bundle, Hosted, Release

MAX_DOCUMENT = 1 << 20


def log(message: str, **fields) -> None:
    print(json.dumps({"msg": message, **fields}), flush=True)


def persist(path: Path, bundle: Bundle) -> None:
    with TemporaryDirectory(dir=path.parent, prefix=".workspace-") as directory:
        temp = Path(directory) / "state.json"
        with temp.open("wb") as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(bundle.model_dump_json().encode())
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)


@dataclass(frozen=True)
class Local:
    config: Path
    state: Path | None = None
    products: Path | None = None

    def load(self, renderer: Renderer, *, recover: bool = False) -> Revision:
        try:
            app = Application.model_validate_json(self.config.read_bytes())
            releases = []
            for pin in app.products:
                file = self.config.parent / "releases" / pin.id / f"{pin.version}.json"
                releases.append(Release.model_validate_json(file.read_bytes()))
            bundle = Bundle(application=app, releases=releases)
            next_revision = renderer.prepare(bundle, self.products)
            if self.state:
                persist(self.state, bundle)
            return next_revision
        except (OSError, ValueError) as exc:
            if not recover or self.state is None or not self.state.is_file():
                raise
            previous = Bundle.model_validate_json(self.state.read_bytes())
            revision = renderer.prepare(previous, self.products)
            log("recovered last valid workspace", revision=revision.id, error=str(exc))
            return revision


async def fetch_release(client: ClientSession, pin: Hosted) -> Release:
    url = f"{pin.origin}/releases/{pin.id}/{pin.version}.json"
    async with client.get(url, allow_redirects=False, headers={"Accept-Encoding": "identity"}) as response:
        if response.status != 200:
            raise ValueError(f"{pin.id}@{pin.version} manifest returned {response.status}")
        body = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            if len(body) + len(chunk) >= MAX_DOCUMENT:
                raise ValueError(f"oversized manifest for {pin.id}")
            body.extend(chunk)
        return Release.model_validate_json(body)


async def discover(
    raw: str, renderer: Renderer, client: ClientSession, *, base: str | None = None
) -> tuple[Revision, dict[str, str]]:
    """Combine installed products and the host release's entries before discovery."""
    documents = [raw] if base is None else [raw, base]
    if sum(len(doc.encode()) for doc in documents) >= MAX_DOCUMENT:
        raise ValueError("oversized hosted workspace")
    adapter = TypeAdapter(list[Hosted])
    pins = [pin for doc in documents for pin in adapter.validate_json(doc)]
    revision = hashlib.sha256("\0".join(documents).encode()).hexdigest()
    if not pins:
        return Revision(revision, {}, set()), {}
    origins = {pin.id: pin.origin for pin in pins}
    if len(origins) != len(pins) or len({pin.basePath for pin in pins}) != len(pins):
        raise ValueError("duplicate hosted product or base path")

    async with asyncio.timeout(20), asyncio.TaskGroup() as group:
        requests = [group.create_task(fetch_release(client, pin)) for pin in pins]
    releases = [task.result() for task in requests]
    first = pins[0]
    home = next((first.basePath + p.path for p in releases[0].routes if p.id == first.navigation[0].route), "")
    app = Application(revision=revision, name="Workspace", home=home, products=pins)
    return renderer.prepare(Bundle(application=app, releases=releases)), origins
