"""App manifests: each app declares itself in apps/<name>/__init__.py as

    from platform_app.core.manifest import AppManifest, NavItem

    APP = AppManifest(
        name="demo",                       # must equal the package directory name
        title="Demo",
        description="Greetings + products reference app",
        nav=[NavItem("Greetings", "demo.home")],
        home_endpoint="demo.home",         # candidate target for the site brand/home link
        order=100,                         # nav ordering across apps (lower first)
        table_prefix="",                   # e.g. "cmd_": `flask new-feature --app` prefixes tables
        site_root=False,                   # True: "/" shows this app's home when no app serves "/"
    )

An app without APP gets a default manifest (title from the name, no nav, no home endpoint).
"""
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class NavItem:
    label: str
    endpoint: str                      # Flask endpoint, e.g. "demo.home"
    roles: tuple[str, ...] = ()        # () = everyone (incl. anonymous); else signed-in users with a role
    login_required: bool = False       # require any signed-in user (ignored when roles are set)

    def visible_to(self, user) -> bool:
        if self.roles:
            return bool(user and user.is_authenticated and user.has_role(*self.roles))
        if self.login_required:
            return bool(user and user.is_authenticated)
        return True


@dataclass(frozen=True)
class AppManifest:
    name: str
    title: str = ""
    description: str = ""
    nav: tuple[NavItem, ...] = field(default_factory=tuple)
    home_endpoint: str | None = None
    order: int = 100
    table_prefix: str = ""             # "" or lowercase ending in "_", e.g. "cmd_" (used by the generator)
    site_root: bool = False            # "/" serves home_endpoint when no enabled app has its own "/" rule

    def __post_init__(self):
        object.__setattr__(self, "nav", tuple(self.nav))
        if self.table_prefix and not re.fullmatch(r"[a-z][a-z0-9]*_", self.table_prefix):
            raise ValueError(f"apps/{self.name}: table_prefix {self.table_prefix!r} must look like 'abc_'")
        if not self.title:
            object.__setattr__(self, "title", self.name.replace("_", " ").title())
