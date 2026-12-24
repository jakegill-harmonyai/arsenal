"""Validate release pins and resolve route ownership before serving any documents."""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]*$")]
Version = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._+-]*$")]
Label = Annotated[str, StringConstraints(pattern=r"\S")]
ASSET = r"^assets/[a-zA-Z0-9_][a-zA-Z0-9_.-]*-[a-zA-Z0-9_-]{8,}\."
Script = Annotated[str, Field(pattern=ASSET + "js$")]
Style = Annotated[str, Field(pattern=ASSET + "css$")]


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Link(Manifest):
    route: Identifier
    label: Label
    icon: str = ""


class Installation(Manifest):
    id: Identifier
    version: Version
    basePath: str = Field(pattern=r"^/[a-z][a-z0-9-]*$")
    group: str = ""
    navigation: list[Link] = Field(default_factory=list)

    @field_validator("basePath")
    @classmethod
    def reject_reserved(cls, path: str) -> str:
        if path in {"/shell", "/products", "/healthz", "/readyz", "/mcp"}:
            raise ValueError(f"reserved base path {path}")
        return path


class Hosted(Installation):
    service: Identifier
    port: int = Field(ge=1, le=65535)
    navigation: list[Link] = Field(min_length=1)

    @property
    def origin(self) -> str:
        return f"http://{self.service}:{self.port}"


class Application(Manifest):
    revision: Version
    name: Label
    home: str
    products: list[Installation]


class Page(Manifest):
    id: Identifier
    title: Label
    path: str = Field(default="", pattern=r"^(/[a-z0-9][a-z0-9_-]*)*$")
    layout: Literal["standard", "fullscreen", "viewer"]
    subpaths: bool = False
    imports: list[Script] = Field(default_factory=list)
    styles: list[Style] = Field(default_factory=list)


class Release(Manifest):
    id: Identifier
    version: Version
    sdk: int = Field(ge=1, le=1)
    entry: Script
    routes: list[Page] = Field(min_length=1)
    imports: list[Script] = Field(default_factory=list)
    styles: list[Style] = Field(default_factory=list)


class Bundle(Manifest):
    """Persistent file format shared with earlier local workspaces."""

    application: Application
    releases: list[Release]


@dataclass(frozen=True)
class Workspace:
    data: dict
    preloads: dict[str, list[str]]


def resolve(bundle: Bundle) -> Workspace:
    app = bundle.application
    products = []
    routes = {}
    preloads = {}
    ids, bases = set(), set()
    for pin, release in zip(app.products, bundle.releases, strict=True):
        if pin.id in ids or pin.basePath in bases:
            raise ValueError(f"duplicate product or base path for {pin.id}")
        ids.add(pin.id)
        bases.add(pin.basePath)
        if (pin.id, pin.version) != (release.id, release.version):
            raise ValueError(f"expected {pin.id}@{pin.version}, received {release.id}@{release.version}")

        prefix = f"/products/{pin.id}/"
        paths = {}
        for page in release.routes:
            path = pin.basePath + page.path
            if page.id in paths or path in routes:
                raise ValueError(f"duplicate route {page.id} at {path}")
            paths[page.id] = path
            preloads[path] = [prefix + name for name in (release.entry, *release.imports, *page.imports)]
            routes[path] = {
                **({"subpaths": True} if page.subpaths else {}),
                "product": pin.id,
                "title": page.title,
                "layout": page.layout,
                "styles": [prefix + name for name in release.styles + page.styles],
            }

        navigation = []
        for link in pin.navigation:
            path = paths.pop(link.route, None)
            if path is None:
                raise ValueError(f"unknown or repeated navigation target {pin.id}/{link.route}")
            navigation.append({**link.model_dump(exclude_defaults=True), "route": path})
        products.append(
            {
                "id": pin.id,
                "version": pin.version,
                "basePath": pin.basePath,
                "apiBase": prefix + "api",
                "entry": prefix + release.entry,
                "group": pin.group,
                "navigation": navigation,
            }
        )
    if app.home not in routes:
        raise ValueError(f"unknown home {app.home}")
    data = {
        "revision": app.revision,
        "name": app.name,
        "home": app.home,
        "products": products,
        "routes": dict(sorted(routes.items())),
    }
    return Workspace(data, preloads)
