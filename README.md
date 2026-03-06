# devpost-api-lite

Lightweight, unofficial Python wrapper for public Devpost endpoints, project pages, and linked GitHub repositories.

## Why this package

- Zero runtime dependencies (Python stdlib only)
- Typed models and stable API surface
- Retries, backoff, rate-limit handling, throttling, optional in-memory cache
- Parallel bulk scouting for hackathon galleries
- PyPI-ready packaging and CI/release workflows

## Install

```bash
pip install devpost-api-lite
```

From source:

```bash
pip install -e .
```

## Python quickstart

```python
from devpost_api import DevpostClient, RetryConfig

client = DevpostClient(
    retry_config=RetryConfig(max_attempts=4, backoff_factor=0.5),
    max_workers=8,
    min_request_interval=0.05,  # optional polite throttle
    cache_ttl=30.0,             # optional response cache
)

software = client.list_software(page=1, query="ai")
project = client.get_project("https://devpost.com/software/api", include_github=True)
treehacks_urls = client.list_hackathon_project_urls("treehacks-2025", pages=2)

print(software[0].name if software else "none")
print(project.github_urls)
print(len(treehacks_urls))
```

## CLI quickstart

If `devpost-api` is not on your `PATH`, use `python -m devpost_api.cli ...`.

```bash
python -m devpost_api.cli software --query ai --page 1
python -m devpost_api.cli project https://devpost.com/software/api --with-github
python -m devpost_api.cli hackathon-projects treehacks-2025 --pages all
python -m devpost_api.cli scout treehacks-2025 --pages 2 --with-github --best-effort
```

## Reliability and production knobs

- `--retries`, `--backoff`, `--max-backoff`, `--jitter`
- `--workers` for parallel bulk operations
- `--min-interval` for global request spacing
- `--cache-ttl` for in-memory GET cache
- `--best-effort` on `project` and `scout` to skip per-item failures

Python equivalents are available via `DevpostClient(...)` and `RetryConfig(...)`.

## Public API

- `DevpostClient.list_software(page=1, query=None)`
- `DevpostClient.list_users(page=1)`
- `DevpostClient.list_hackathons(page=1, status=None)`
- `DevpostClient.get_project(slug_or_url, include_github=False, raise_on_error=True)`
- `DevpostClient.get_github_repo(url_or_owner_repo)`
- `DevpostClient.get_github_repos(urls_or_owner_repo, raise_on_error=True)`
- `DevpostClient.list_hackathon_project_urls(hackathon_slug_or_url, pages=1)`
- `DevpostClient.scout_hackathon_projects(hackathon_slug_or_url, pages=1, include_github=False, raise_on_error=True)`
- `DevpostClient.clear_cache()`

## Dev workflow

Run tests:

```bash
python -m unittest discover -s tests
```

Build and check:

```bash
python -m pip install --upgrade build twine
python -m build
python -m twine check dist/*
```

## Notes

- This package is unofficial and not affiliated with Devpost.
- Use responsibly and comply with Devpost and GitHub terms/policies.
