import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status

from app.config import get_settings
from app.services.github_service import fetch_pr_files, post_pr_review
from app.agent.reviewer_graph import reviewer_graph
from app.db.supabase_store import save_pr_review

logger = logging.getLogger(__name__)
router = APIRouter()


def _valid_signature(raw_body: bytes, signature: str | None) -> bool:
    secret = get_settings().github_webhook_secret
    if secret is None or not secret.get_secret_value().strip() or not signature:
        return False
    expected = "sha256=" + hmac.new(
        secret.get_secret_value().encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


async def review_pull_request(
    owner: str,
    repo: str,
    pr_number: int,
    commit_sha: str,
) -> None:
    repo_full_name = f"{owner}/{repo}"
    try:
        files = await fetch_pr_files(owner, repo, pr_number)
        result = await reviewer_graph.ainvoke(
            {
                "owner": owner,
                "repo": repo,
                "pr_number": pr_number,
                "files": files,
            }
        )
        await post_pr_review(
            owner,
            repo,
            pr_number,
            commit_sha,
            result["summary"],
            result["inline_comments"],
        )
        save_pr_review(
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            commit_sha=commit_sha,
            status="posted",
            summary=result["summary"],
            findings=[
                finding.model_dump(mode="json")
                for finding in result.get("result", {}).findings
            ],
        )
        logger.info("PR review posted for %s#%d", repo_full_name, pr_number)
    except Exception as exc:
        logger.error(
            "PR review failed for %s#%d (%s)",
            repo_full_name,
            pr_number,
            type(exc).__name__,
        )
        try:
            save_pr_review(
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                commit_sha=commit_sha,
                status="failed",
                summary="Review failed; see application logs.",
                findings=[],
            )
        except Exception as save_exc:
            logger.error(
                "Could not persist failed PR review for %s#%d (%s)",
                repo_full_name,
                pr_number,
                type(save_exc).__name__,
            )


@router.post("/webhooks/github", status_code=status.HTTP_202_ACCEPTED)
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
    x_github_event: str | None = Header(default=None),
):
    raw_body = await request.body()
    if not _valid_signature(raw_body, x_hub_signature_256):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")
    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON body")

    if x_github_event != "pull_request":
        return {"status": "ignored"}
    if not isinstance(payload, dict) or payload.get("action") not in {"opened", "synchronize"}:
        return {"status": "ignored"}

    pull_request = payload.get("pull_request")
    repository = payload.get("repository")
    if not isinstance(pull_request, dict) or not isinstance(repository, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid event payload")
    owner_data = repository.get("owner")
    if not isinstance(owner_data, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid repository owner")
    owner = owner_data.get("login")
    repo = repository.get("name")
    pr_number = payload.get("number")
    head = pull_request.get("head")
    commit_sha = head.get("sha") if isinstance(head, dict) else None
    if (
        not isinstance(owner, str)
        or not isinstance(repo, str)
        or not isinstance(pr_number, int)
        or not isinstance(commit_sha, str)
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid pull request data")

    background_tasks.add_task(review_pull_request, owner, repo, pr_number, commit_sha)
    return {"status": "accepted"}
