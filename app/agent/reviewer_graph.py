import asyncio
import logging
import re
from typing import Literal, TypedDict

from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from app.config import get_settings, require_secret
from app.db.supabase_store import retrieve_relevant_rules

logger = logging.getLogger(__name__)


class ReviewFinding(BaseModel):
    file_path: str
    line: int = Field(ge=1)
    severity: Literal["critical", "high", "medium", "low", "info"]
    rule_violated: str
    explanation: str
    suggested_fix: str


class ReviewResult(BaseModel):
    summary: str
    findings: list[ReviewFinding] = Field(default_factory=list)


class ReviewState(TypedDict, total=False):
    owner: str
    repo: str
    pr_number: int
    files: list[dict]
    review_context: str
    relevant_rules: list[dict]
    changed_lines: dict[str, set[int]]
    result: ReviewResult
    summary: str
    inline_comments: list[dict]


def _changed_lines(patch: str) -> set[int]:
    changed: set[int] = set()
    new_line = 0
    for line in patch.splitlines():
        if line.startswith("@@"):
            match = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
            if match:
                new_line = int(match.group(1))
            continue
        if line.startswith("+++"):
            continue
        if line.startswith("+"):
            changed.add(new_line)
            new_line += 1
        elif line.startswith("-") or line.startswith("\\"):
            continue
        else:
            new_line += 1
    return changed


async def retrieve_context(state: ReviewState) -> dict:
    files = state.get("files", [])
    changed_lines = {
        file["filename"]: _changed_lines(file["patch"])
        for file in files
        if file.get("patch")
    }
    patch_context = "\n\n".join(
        f"FILE: {file['filename']}\n{file['patch']}" for file in files if file.get("patch")
    )
    concise_context = patch_context[:40000]
    if not concise_context:
        return {
            "relevant_rules": [],
            "changed_lines": changed_lines,
            "review_context": "No reviewable patches were provided.",
        }
    rules = await asyncio.to_thread(retrieve_relevant_rules, concise_context)
    return {
        "relevant_rules": rules,
        "changed_lines": changed_lines,
        "review_context": concise_context,
    }


async def analyze_diff(state: ReviewState) -> dict:
    settings = get_settings()
    api_key = require_secret(settings.gemini_api_key, "GEMINI_API_KEY")
    model = ChatGoogleGenerativeAI(
        model="gemini-2.0-flash",
        google_api_key=api_key,
        temperature=0,
    ).with_structured_output(ReviewResult)
    rules = state.get("relevant_rules", [])
    prompt = (
        "Review the supplied pull request diff for concrete security issues, logic bugs, "
        "edge cases, and violations of the supplied engineering rules. Examine only added "
        "or modified lines. Use the absolute new-file line number from the diff. Do not "
        "invent findings; return an empty findings list when there are no actionable issues. "
        "Keep the summary concise. Suggested fixes must be actionable.\n\n"
        f"Relevant engineering rules:\n{rules}\n\n"
        f"Pull request diff:\n{state.get('review_context', '')}"
    )
    result = await model.ainvoke(prompt)
    if not isinstance(result, ReviewResult):
        result = ReviewResult.model_validate(result)
    return {"result": result}


async def format_review(state: ReviewState) -> dict:
    result = state.get("result", ReviewResult(summary="Review completed."))
    changed_lines = state.get("changed_lines", {})
    inline_comments = []
    for finding in result.findings:
        if finding.line not in changed_lines.get(finding.file_path, set()):
            logger.info(
                "Omitting finding outside changed lines for %s at line %d",
                finding.file_path,
                finding.line,
            )
            continue
        inline_comments.append(
            {
                "path": finding.file_path,
                "line": finding.line,
                "side": "RIGHT",
                "body": (
                    f"**{finding.severity.upper()} — {finding.rule_violated}**\n\n"
                    f"{finding.explanation}\n\n"
                    f"Suggested fix: {finding.suggested_fix}"
                ),
            }
        )

    summary_parts = [result.summary.strip() or "Automated review completed."]
    if result.findings:
        summary_parts.append("\n### Findings")
        for finding in result.findings:
            summary_parts.append(
                f"- **{finding.severity.upper()}** `{finding.file_path}:{finding.line}` — "
                f"{finding.explanation} Suggested fix: {finding.suggested_fix}"
            )
    return {"summary": "\n\n".join(summary_parts), "inline_comments": inline_comments}


def build_reviewer_graph():
    graph = StateGraph(ReviewState)
    graph.add_node("retrieve_context", retrieve_context)
    graph.add_node("analyze_diff", analyze_diff)
    graph.add_node("format_review", format_review)
    graph.set_entry_point("retrieve_context")
    graph.add_edge("retrieve_context", "analyze_diff")
    graph.add_edge("analyze_diff", "format_review")
    graph.add_edge("format_review", END)
    return graph.compile()


reviewer_graph = build_reviewer_graph()
