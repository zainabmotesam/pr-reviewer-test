import logging

from app.db.supabase_store import add_coding_rule

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

RULES = [
    (
        "Keep secrets out of source",
        "security",
        "Never hardcode API keys, passwords, tokens, or private credentials. Load secrets from "
        "a managed environment or secret store, and never log or return them.",
    ),
    (
        "Prevent SQL injection",
        "security",
        "Use parameterized queries or a safe query builder for all database inputs. Never "
        "concatenate untrusted values into SQL statements.",
    ),
    (
        "Handle async and network failures",
        "reliability",
        "Apply timeouts to network calls and handle expected connection, timeout, and response "
        "errors explicitly. Avoid blocking synchronous I/O inside async request handlers.",
    ),
    (
        "Avoid N+1 database queries",
        "performance",
        "Fetch related records in batches or with joins instead of issuing one database request "
        "per item in a loop.",
    ),
    (
        "Validate external inputs",
        "reliability",
        "Validate and constrain data received from users, webhooks, APIs, and other external "
        "systems before using it. Reject malformed or unexpected values clearly.",
    ),
    (
        "Keep functions modular and readable",
        "maintainability",
        "Give functions a focused responsibility, use descriptive names, and prefer small "
        "composable units over deeply nested or overly long functions.",
    ),
]


def main() -> None:
    for title, category, content in RULES:
        add_coding_rule(title, category, content)
        logging.info("Seeded coding rule: %s", title)


if __name__ == "__main__":
    main()
