"""Version request and response schemas."""

from pydantic import BaseModel, Field


class VersionOut(BaseModel):
    """Version representation returned by the API.

    :param name: Version string.
    :param locales: Available locale codes for this version.
    :param refs: Ref names pointing to this version.
    :param build: True for a build: its name is ``@`` plus the
        uploader's build key, and it lives while a ref points to it.
    :param built_at: When the newest locale was built (ISO 8601,
        UTC), or uploaded when no build time was given.
    """

    name: str
    locales: list[str] = Field(default_factory=list)
    refs: list[str] = Field(default_factory=list)
    build: bool = False
    built_at: str | None = None


class ResolveOut(BaseModel):
    """Result of a version+locale resolution.

    :param version: Resolved version string.
    :param locale: Resolved locale code (may differ from
        requested if a fallback was applied).
    :param fallback_used: True when a locale fallback was
        applied.
    """

    version: str
    locale: str
    fallback_used: bool
