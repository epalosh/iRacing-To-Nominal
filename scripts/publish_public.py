"""Publish web/public/index.html to Vercel as a public production deployment.

Reads the Vercel token from the VERCEL_TOKEN environment variable (so no secret is
stored in the repo). Re-run after editing the page to redeploy; the project's SSO
deployment protection is turned off each run so the URL stays publicly viewable.

    # PowerShell
    $env:VERCEL_TOKEN = "vcp_..."; .venv\\Scripts\\python.exe -m scripts.publish_public
    # bash
    VERCEL_TOKEN=vcp_... .venv/Scripts/python.exe -m scripts.publish_public
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path

import httpx

PROJECT = "iracing-leaderboard"


def main(argv: list[str]) -> int:
    tok = os.environ.get("VERCEL_TOKEN")
    if not tok:
        print("Set VERCEL_TOKEN (a Vercel account token) in the environment first.")
        return 2
    b = {"Authorization": "Bearer " + tok}

    page = Path(__file__).resolve().parents[1] / "web" / "public" / "index.html"
    if not page.exists():
        print("Page not found:", page)
        return 2
    data = page.read_bytes()
    sha = hashlib.sha1(data).hexdigest()
    size = len(data)

    who = httpx.get("https://api.vercel.com/v2/user", headers=b, timeout=20).json().get("user", {})
    team = who.get("defaultTeamId")
    params = {"teamId": team} if team else {}
    print(f"Deploying as {who.get('username')} ({who.get('email')})...")

    httpx.post(
        "https://api.vercel.com/v2/files", params=params,
        headers={**b, "Content-Type": "application/octet-stream", "x-vercel-digest": sha},
        content=data, timeout=60,
    ).raise_for_status()

    dep = httpx.post(
        "https://api.vercel.com/v13/deployments", params=params,
        headers={**b, "Content-Type": "application/json"},
        json={"name": PROJECT, "files": [{"file": "index.html", "sha": sha, "size": size}],
              "projectSettings": {"framework": None}, "target": "production"},
        timeout=60,
    )
    dep.raise_for_status()
    d = dep.json()
    dep_id, url, aliases = d.get("id"), d.get("url"), d.get("alias") or []
    state = d.get("readyState") or d.get("status")
    for _ in range(40):
        if state in ("READY", "ERROR", "CANCELED"):
            break
        time.sleep(3)
        st = httpx.get(f"https://api.vercel.com/v13/deployments/{dep_id}",
                       params=params, headers=b, timeout=30).json()
        state = st.get("readyState") or st.get("status")
        url = st.get("url") or url
        aliases = st.get("alias") or aliases

    # Keep the project publicly viewable (idempotent; disables SSO deployment protection).
    httpx.patch(f"https://api.vercel.com/v9/projects/{PROJECT}", params=params,
                headers={**b, "Content-Type": "application/json"},
                json={"ssoProtection": None}, timeout=30)

    print("state:", state)
    for u in (aliases + ([url] if url else [])):
        print("  https://" + u)
    return 0 if state == "READY" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
