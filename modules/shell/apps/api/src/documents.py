"""Compile the complete browser bootstrap for every route once per revision."""

import gzip
import json
import mimetypes
from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.requests import Request
from starlette.responses import Response

from .workspace import Bundle, resolve

STATIC = Path(__file__).resolve().parents[2] / "web/static"
IMMUTABLE = "public, max-age=31536000, immutable"
PRIVATE = "private, no-store"


def headers(cache: str = PRIVATE) -> dict[str, str]:
    return {"Cache-Control": cache, "X-Content-Type-Options": "nosniff"}


@dataclass(frozen=True)
class Resource:
    raw: bytes
    content_type: str
    compressed: bytes | None

    @classmethod
    def prepare(cls, raw: bytes, content_type: str) -> "Resource":
        compressed = None if content_type.startswith("font/") else gzip.compress(raw, compresslevel=6, mtime=0)
        return cls(raw, content_type, compressed)

    def response(self, request: Request, revision: str | None = None) -> Response:
        body = self.raw
        extra = headers(IMMUTABLE if revision is None else PRIVATE)
        if revision is not None:
            extra["X-Shell-Revision"] = revision
        if self.compressed is not None:
            extra["Vary"] = "Accept-Encoding"
            if any(token.strip().lower() == "gzip" for token in request.headers.get("accept-encoding", "").split(",")):
                extra["Content-Encoding"] = "gzip"
                body = self.compressed
        extra["Content-Length"] = str(len(body))
        return Response(b"" if request.method == "HEAD" else body, media_type=self.content_type, headers=extra)


@dataclass(frozen=True)
class Revision:
    id: str
    pages: dict[str, Resource]
    subpaths: set[str]

    def document(self, path: str) -> Resource | None:
        if page := self.pages.get(path):
            return page
        while path := path.rpartition("/")[0]:
            if path in self.subpaths:
                return self.pages[path]
        return None


def product_file(root: Path, path: str) -> Path:
    file = (root / path.removeprefix("/products/")).resolve(strict=True)
    if not file.is_relative_to(root) or not file.is_file() or file.stat().st_size == 0:
        raise ValueError(f"invalid product asset {path}")
    return file


class Renderer:
    def __init__(self) -> None:
        env = Environment(
            loader=FileSystemLoader(STATIC), autoescape=True, undefined=StrictUndefined, keep_trailing_newline=True
        )
        env.policies["json.dumps_kwargs"] = {"sort_keys": False, "separators": (",", ":"), "ensure_ascii": False}
        self.template = env.get_template("document.html")
        dist = STATIC / "dist"
        self.host = json.loads((dist / "host.json").read_bytes())
        self.host["imports"] = dict(sorted(self.host["imports"].items()))
        self.assets = {
            f"/shell/assets/{file.name}": Resource.prepare(
                file.read_bytes(), mimetypes.guess_file_type(file)[0] or "application/octet-stream"
            )
            for file in (dist / "assets").iterdir()
            if file.is_file()
        }

    def prepare(self, bundle: Bundle, products: Path | None = None) -> Revision:
        workspace = resolve(bundle)
        pages, subpaths = {}, set()
        for path, page in workspace.data["routes"].items():
            preloads = workspace.preloads[path]
            if products is not None:
                for name in preloads + page["styles"]:
                    product_file(products, name)
            html = self.template.render(workspace=workspace.data, page=page, host=self.host, preloads=preloads)
            pages[path] = Resource.prepare(html.encode(), "text/html")
            if page.get("subpaths"):
                subpaths.add(path)
        pages["/"] = pages[bundle.application.home]
        return Revision(bundle.application.revision, pages, subpaths)
