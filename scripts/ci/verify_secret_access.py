"""Verify that GitHub hands the cloud passwords to the base branch and nothing else.

    python3 scripts/ci/verify_secret_access.py --environment tidb-cloud --branch NAME

The passwords are secrets of a GitHub environment. Every branch gets them unless the
environment names the branches that may, and a job that asks for a missing environment
makes GitHub create one without such a rule. So the job that needs the passwords starts
only after this script has seen the rule.

It writes ``ready=true`` to ``$GITHUB_OUTPUT`` if exactly this branch gets the secrets,
and ``ready=false`` if the environment does not exist yet. Anything else is an error.
``REPOSITORY_SECRETS=true`` is one too: it says that a password was stored for the
whole repository, where every branch can read it.

Reads settings only; GitHub never shows the value of a secret. Needs nothing but
Python's standard library, so no other code runs next to the token.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

GUIDE = "See docs/CLOUD_DATABASE.md."


def api(path: str) -> Any:
    """GitHub's answer about this repository; None if there is no such thing."""
    request = Request(  # noqa: S310 - the address comes from GitHub's runner
        f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"},
    )
    try:
        with urlopen(request, timeout=30) as answer:  # noqa: S310
            return json.load(answer)
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def who_gets_the_secrets(environment: str) -> list[str] | None:
    """The branches and tags that the environment names; None if it does not exist."""
    found = api(f"environments/{environment}")
    if found is None:
        return None
    policy = found["deployment_branch_policy"]
    if policy is None:
        return ["every branch"]
    if not policy["custom_branch_policies"]:
        return ["every protected branch"]
    rules = api(f"environments/{environment}/deployment-branch-policies?per_page=100")
    return [f"the {rule.get('type', 'branch')} {rule['name']}" for rule in rules["branch_policies"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify which branch gets the cloud passwords.")
    parser.add_argument("--environment", required=True)
    parser.add_argument("--branch", required=True)
    args = parser.parse_args(argv)
    if os.environ.get("REPOSITORY_SECRETS") == "true":
        print(
            "::error::A secret of the cloud copy is stored for the whole repository, so every "
            f"branch can read it. Delete it there and add it to the environment. {GUIDE}"
        )
        return 1
    allowed = who_gets_the_secrets(args.environment)
    if allowed is None:
        print(
            f"::notice::The environment {args.environment} does not exist yet, so the cloud copy "
            f"is not loaded. {GUIDE}"
        )
    elif allowed != [f"the branch {args.branch}"]:
        print(
            f"::error::Only the branch {args.branch} may get the secrets of the environment "
            f"{args.environment}. Now it is: {', '.join(allowed) or 'nobody'}. {GUIDE}"
        )
        return 1
    else:
        print(f"Only the branch {args.branch} gets the secrets of {args.environment}.")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as handle:
        handle.write(f"ready={'false' if allowed is None else 'true'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
