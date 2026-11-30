from functools import lru_cache

from langchain_google_genai import GoogleGenerativeAIEmbeddings
from supabase import Client, create_client

from app.config import get_settings, require_secret


@lru_cache
def _get_supabase_client() -> Client:
    settings = get_settings()
    url = settings.supabase_url
    if not url or not url.strip():
        raise RuntimeError("Required configuration SUPABASE_URL is not set.")
    key = require_secret(settings.supabase_service_role_key, "SUPABASE_SERVICE_ROLE_KEY")
    return create_client(url, key)


@lru_cache
def _get_embeddings() -> GoogleGenerativeAIEmbeddings:
    api_key = require_secret(get_settings().gemini_api_key, "GEMINI_API_KEY")
    return GoogleGenerativeAIEmbeddings(
        model="models/gemini-embedding-001",
        google_api_key=api_key,
    )


def add_coding_rule(title: str, category: str, content: str) -> dict:
    embedding = _get_embeddings().embed_query(content, output_dimensionality=768)
    response = (
        _get_supabase_client()
        .table("coding_rules")
        .insert(
            {
                "title": title,
                "category": category,
                "content": content,
                "embedding": embedding,
            }
        )
        .execute()
    )
    return response.data[0]


def retrieve_relevant_rules(
    query_text: str,
    match_threshold: float = 0.5,
    match_count: int = 5,
) -> list[dict]:
    embedding = _get_embeddings().embed_query(query_text, output_dimensionality=768)
    response = _get_supabase_client().rpc(
        "match_coding_rules",
        {
            "query_embedding": embedding,
            "match_threshold": match_threshold,
            "match_count": match_count,
        },
    ).execute()
    return response.data


def save_pr_review(
    repo_full_name: str,
    pr_number: int,
    commit_sha: str,
    status: str,
    summary: str,
    findings: list[dict],
) -> dict:
    response = (
        _get_supabase_client()
        .table("pr_reviews")
        .insert(
            {
                "repo_full_name": repo_full_name,
                "pr_number": pr_number,
                "commit_sha": commit_sha,
                "status": status,
                "summary": summary,
                "findings": findings,
            }
        )
        .execute()
    )
    return response.data[0]
