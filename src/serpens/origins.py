"""Virtual origins shared by the native hosts and generated desktop assets."""

from dataclasses import dataclass
from functools import cached_property
import re


_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+invalid")


@dataclass(frozen=True)
class WebOrigins:
    app_host: str = "app.serpens.invalid"
    sdk_host: str = "sdk.serpens.invalid"
    isolation_host: str = "isolation.serpens.invalid"
    scheme: str = "https"

    @classmethod
    def load(cls, settings):
        if not isinstance(settings, dict) or settings.keys() - {"app_host", "sdk_host", "isolation_host"}:
            raise ValueError("security.origins accepts app_host, sdk_host and isolation_host")
        origins = cls(**settings)
        for key, value in settings.items():
            if not isinstance(value, str) or len(value) > 253 or not _HOST.fullmatch(value):
                raise ValueError(f"security.origins.{key} must be a lowercase virtual host ending in .invalid")
        if len(set(origins.hosts)) != 3:
            raise ValueError("security.origins must use three distinct hosts")
        return origins

    @property
    def hosts(self):
        return self.app_host, self.sdk_host, self.isolation_host

    @property
    def app(self):
        return f"{self.scheme}://{self.app_host}"

    @property
    def sdk(self):
        return f"{self.scheme}://{self.sdk_host}"

    @property
    def isolation(self):
        return f"{self.scheme}://{self.isolation_host}"

    @property
    def app_url(self):
        return self.app + "/index.html"

    @property
    def frame_url(self):
        return self.isolation + "/index.html"

    @cached_property
    def _aliases(self):
        # Older SDKs and app HTML use the original HTTPS URLs as portable asset references.
        replacements = {}
        for default, current in zip(DEFAULT_ORIGINS.hosts, self.hosts, strict=True):
            replacements[f"https://{default}".encode()] = f"{self.scheme}://{current}".encode()
        return replacements

    def render(self, data: bytes) -> bytes:
        return _ASSET_ORIGIN.sub(lambda match: self._aliases[match[0]], data)


DEFAULT_ORIGINS = WebOrigins()
_ASSET_ORIGIN = re.compile(
    rb"(?:"
    + b"|".join(re.escape(f"https://{host}".encode()) for host in DEFAULT_ORIGINS.hosts)
    + rb")(?=$|[/\s'\";?#)])"
)
