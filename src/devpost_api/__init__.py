"""Unofficial Devpost API client with typed models and CLI."""

from ._meta import __version__
from .client import (
    BatchFailure,
    DevpostClient,
    GitHubRepoBatchResult,
    ProjectBatchResult,
    RetryConfig,
)
from .exceptions import (
    DevpostAPIError,
    GitHubResolutionError,
    HTTPStatusError,
    ParseError,
    RateLimitError,
)
from .models import (
    CreatorProfile,
    ExternalLink,
    GitHubRepo,
    HackathonProjectsPage,
    HackathonSummary,
    ProjectDetails,
    SoftwareSummary,
    UserSummary,
)
from .parsing import (
    github_owner_repo,
    hackathon_gallery_url,
    parse_hackathon_gallery_page,
    slug_from_project_url,
    to_hackathon_url,
    to_project_url,
)

__all__ = [
    "DevpostClient",
    "BatchFailure",
    "ProjectBatchResult",
    "GitHubRepoBatchResult",
    "RetryConfig",
    "DevpostAPIError",
    "HTTPStatusError",
    "ParseError",
    "GitHubResolutionError",
    "RateLimitError",
    "SoftwareSummary",
    "UserSummary",
    "HackathonSummary",
    "HackathonProjectsPage",
    "CreatorProfile",
    "ExternalLink",
    "GitHubRepo",
    "ProjectDetails",
    "to_project_url",
    "to_hackathon_url",
    "slug_from_project_url",
    "github_owner_repo",
    "hackathon_gallery_url",
    "parse_hackathon_gallery_page",
    "__version__",
]
