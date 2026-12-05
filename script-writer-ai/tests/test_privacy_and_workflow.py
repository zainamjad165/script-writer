from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_the_privacy_page_discloses_what_the_tool_really_does():
    text = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
    for needle in ("Google", "free tier", "private channel", "developer", "browser session",
                   "We don't sell your data", "not legal advice", "[YOUR EMAIL]", "Children",
                   "Microsoft", "Pexels", "Pictures you upload", "not sent to the developer's channel"):
        assert needle in text, needle


def test_the_workflow_runs_the_tests_from_the_project_folder():
    workflow = ROOT / "repo-root" / ".github" / "workflows" / "tests.yml"
    if not workflow.exists():
        pytest.skip("the workflow has already been copied to the repository root")
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    job = data["jobs"]["test"]
    assert job["defaults"]["run"]["working-directory"] == "script-writer-ai"
    uses = [s["uses"] for s in job["steps"] if "uses" in s]
    assert any(u.startswith("actions/checkout@v") for u in uses) and any(u.startswith("actions/setup-python@v") for u in uses)
    assert any("pytest" in s.get("run", "") for s in job["steps"])
    assert data["permissions"] == {"contents": "read"}
