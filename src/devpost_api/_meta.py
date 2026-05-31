"""Package metadata used across runtime and docs."""

PACKAGE_NAME = "devpost-api"
__version__ = "1.0.2"


def default_user_agent() -> str:
    """Build the default user-agent from package metadata."""
    return f"{PACKAGE_NAME}/{__version__}"
