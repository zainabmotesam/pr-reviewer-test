import httpx

from app.config import get_settings, require_secret

GITHUB_API_URL = "https://api.github.com"
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock"}


def _headers() -> dict[str, str]:
    token = require_secret(get_settings().github_token, "GITHUB_TOKEN")
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }


async def fetch_pr_files(owner: str, repo: str, pr_number: int) -> list[dict]:
    async with httpx.AsyncClient(
        base_url=GITHUB_API_URL,
        headers=_headers(),
        timeout=30.0,
    ) as client:
        response = await client.get(
            f"/repos/{owner}/{repo}/pulls/{pr_number}/files",
            params={"per_page": 100},
        )
        response.raise_for_status()
        files = response.json()
    return [
        file
        for file in files
        if file.get("filename", "").rsplit("/", 1)[-1].lower() not in LOCKFILES
        and file.get("patch")
    ]


async def post_pr_review(
    owner: str,
    repo: str,
    pr_number: int,
    commit_sha: str,
    summary: str,
    inline_comments: list[dict],
) -> dict:
    headers = _headers()
    review_payload = {
        "commit_id": commit_sha,
        "body": summary,
        "event": "COMMENT",
        "comments": inline_comments,
    }
    async with httpx.AsyncClient(
        base_url=GITHUB_API_URL,
        headers=headers,
        timeout=30.0,
    ) as client:
        response = await client.post(
            f"/repos/{owner}/{repo}/pulls/{pr_number}/reviews",
            json=review_payload,
        )
        if response.status_code == 422 and inline_comments:
            fallback = await client.post(
                f"/repos/{owner}/{repo}/issues/{pr_number}/comments",
                json={"body": summary},
            )
            fallback.raise_for_status()
            return fallback.json()
        response.raise_for_status()
        return response.json()
