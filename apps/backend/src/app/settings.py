"""Application settings loaded from environment variables.

Uses pydantic-settings so all configuration is validated at startup.
All variables are prefixed with DOCROOT_API_.
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Docroot application settings.

    :param data_root: Filesystem path where namespace data is stored.
    :param oauth_jwks_url: JWKS endpoint URL. Supports file:// for
        local dev.
    :param oauth_audience: Expected JWT audience. Empty string
        disables audience validation.
    :param oauth_issuer: Expected JWT issuer (``iss`` claim). Empty
        string disables issuer validation.
    :param oauth_role_extractor: Name of the role extractor to use.
        Currently only 'keycloak' is supported.
    :param cors_origins: Comma-separated allowed CORS origins, or
        '*'.
    :param zip_max_files: Maximum number of files in an uploaded ZIP.
    :param zip_max_extracted_mb: Maximum extracted size in MB for a
        ZIP archive.
    :param log_level: Logging level (DEBUG, INFO, WARNING, ERROR).
    :param cookie_secure: Append the ``Secure`` attribute to the
        session cookie (required for HTTPS deployments).
    :param oauth_ca_bundle: Path to a PEM CA certificate or bundle
        used to verify the JWKS endpoint's TLS certificate.  Set
        this when the IDP is behind an internal or self-signed CA.
        Leave empty to use the system default trust store.
    :param oauth_verify_ssl: Set to ``False`` to disable TLS
        certificate verification when fetching the JWKS endpoint.
        **Only use in non-production / trusted-network environments.**
        A warning is logged on startup when verification is disabled.
    :param keycloak_client_allowlist: Optional list of Keycloak
        client IDs whose roles are included.  When non-empty only
        roles from listed clients appear in the extracted role set.
        Takes precedence over *keycloak_client_denylist*.
    :param keycloak_client_denylist: List of Keycloak client IDs
        whose roles are excluded.  Applied only when
        *keycloak_client_allowlist* is empty.
    :param disk_usage_low_space_threshold_gb: Minimum free disk
        space in GB below which a mount group is flagged as low.
        Defaults to ``1.0`` (1 GB).
    """

    model_config = SettingsConfigDict(
        env_prefix="DOCROOT_API_",
        env_file=".env",
        env_file_encoding="utf-8",
    )

    data_root: str = Field(default="/data")
    oauth_jwks_url: str = Field(default="")
    oauth_audience: str = Field(default="")
    oauth_issuer: str = Field(default="")
    oauth_role_extractor: str = Field(default="keycloak")
    cors_origins: str = Field(default="*")
    zip_max_files: int = Field(default=500)
    zip_max_extracted_mb: int = Field(default=500)
    log_level: str = Field(default="INFO")
    cookie_secure: bool = Field(default=False)
    oauth_ca_bundle: str = Field(default="")
    oauth_verify_ssl: bool = Field(default=True)
    keycloak_client_allowlist: list[str] = Field(default_factory=list)
    keycloak_client_denylist: list[str] = Field(default_factory=list)
    disk_usage_low_space_threshold_gb: float = Field(default=1.0)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the singleton Settings instance.

    Cached via :func:`functools.lru_cache` — no global variable
    is needed.

    :returns: Application settings loaded from environment.
    """
    return Settings()
