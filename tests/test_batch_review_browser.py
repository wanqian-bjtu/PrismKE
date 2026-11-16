"""Real checkbox interactions against isolated persisted queues."""

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright
from test_frontend_browser import _free_port, _open_workspace_page

pytestmark = pytest.mark.browser


def test_empty_batch_identity_stays_disabled_without_initialization_error(batch_workspace):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1500, "height": 1050})
        page.goto(batch_workspace + "/ui/", wait_until="domcontentloaded")
        _open_workspace_page(page, "media-knowledge", "visual-review")
        batch = page.locator("#visual-batch-review")
        batch.get_by_role("button", name="Select all pending tasks in this view").click()
        expect(batch).to_contain_text("Selected 3 tasks", timeout=15000)
        expect(batch).to_contain_text("Reviewer and reason are required.")
        submit = batch.get_by_role("button", name="Submit batch review", exact=True)
        expect(submit).to_be_disabled()
        reviewer = batch.get_by_label("Batch reviewer (required)", exact=True)
        reviewer.fill("tester")
        expect(submit).to_be_disabled()
        reviewer.clear()
        expect(batch).to_contain_text("Reviewer and reason are required.")
        expect(submit).to_be_disabled()
        expect(page.locator(".toast-wrap")).not_to_contain_text("error reference")
        browser.close()


@pytest.fixture
def batch_workspace(tmp_path):
    root = Path(__file__).resolve().parents[1]
    port = _free_port()
    env = {**os.environ, "PYTHONPATH": str(root)}
    log = (tmp_path / "server.log").open("w")
    process = subprocess.Popen(
        [
            sys.executable,
            "tests/serve_batch_review_demo.py",
            "--port",
            str(port),
            "--runtime",
            str(tmp_path / "runtime"),
        ],
        cwd=root,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(900):
            try:
                if httpx.get(base + "/api/v1/health", timeout=0.5).is_success:
                    break
            except httpx.HTTPError:
                pass
            if process.poll() is not None:
                log.flush()
                raise AssertionError((tmp_path / "server.log").read_text())
            time.sleep(0.1)
        else:
            raise AssertionError("batch fixture startup timeout")
        yield base
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()


def choose(scope, label, option):
    scope.get_by_label(label, exact=True).click()
    scope.get_by_role("option", name=option, exact=True).click()


def test_visual_batch_partial_failure_and_retained_fields(batch_workspace):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={"width": 1500, "height": 1050})
        page = context.new_page()
        page.goto(batch_workspace + "/ui/", wait_until="domcontentloaded")
        _open_workspace_page(page, "media-knowledge", "visual-review")
        batch = page.locator("#visual-batch-review")
        table = page.locator("#visual-review-task-table label.checkbox-container").filter(
            has_not_text="Toggle all:"
        )
        batch.get_by_role("button", name="Select all pending tasks in this view").click()
        expect(batch).to_contain_text("Selected 3 tasks", timeout=15000)
        expect(table.get_by_role("checkbox", checked=True)).to_have_count(3)
        batch.get_by_role("button", name="Clear selection").click()
        expect(table.get_by_role("checkbox", checked=True)).to_have_count(0)
        # Clicking an individual boolean cell also changes the selected count.
        table.get_by_role("checkbox").first.check()
        expect(batch).to_contain_text("Selected 1 tasks")
        batch.get_by_role("button", name="Select all pending tasks in this view").click()
        choose(batch, "Batch decision", "Approve")
        submit = batch.get_by_role("button", name="Submit batch review", exact=True)
        expect(submit).to_be_disabled()
        batch.get_by_label("Batch reviewer (required)", exact=True).fill("tester")
        batch.get_by_label("Batch reason (required)", exact=True).fill("checked image")
        confirm = batch.get_by_role("checkbox")
        confirm.check()
        expect(submit).to_be_enabled(timeout=15000)
        batch.get_by_label("Batch reason (required)", exact=True).fill("checked image again")
        expect(confirm).not_to_be_checked()
        confirm.check()
        expect(submit).to_be_enabled()
        submit.click()
        expect(batch).to_contain_text("Succeeded 2; failed 1", timeout=20000)
        expect(confirm).not_to_be_checked()
        expect(batch.get_by_label("Batch reviewer (required)", exact=True)).to_have_value("tester")
        expect(batch.get_by_label("Batch reason (required)", exact=True)).to_have_value(
            "checked image again"
        )
        expect(table.get_by_role("checkbox", checked=True)).to_have_count(1)
        expect(batch).to_contain_text("Visual target is unresolved")
        # Viewing evidence does not clear the failed task's selection.
        selector = page.get_by_label("Select task", exact=True).filter(visible=True)
        selector.click()
        page.get_by_role("option").first.click()
        expect(table.get_by_role("checkbox", checked=True)).to_have_count(1)
        expect(page.locator("#visual-review-preview img")).to_be_visible()
        choose(batch, "Batch decision", "Reject")
        confirm.check()
        expect(submit).to_be_enabled()
        submit.click()
        expect(batch).to_contain_text("Succeeded 1; failed 0", timeout=20000)
        expect(table.get_by_role("checkbox", checked=True)).to_have_count(0)
        assert httpx.get(batch_workspace + "/api/v1/runs/run:batch").status_code == 200
        page.get_by_role("button", name="Refresh visual review queue", exact=True).click()
        expect(table.get_by_role("checkbox", checked=True)).to_have_count(0)
        _open_workspace_page(page, "build-execution", "build")
        _open_workspace_page(page, "media-knowledge", "visual-review")
        expect(batch.get_by_label("Batch reviewer (required)", exact=True)).to_have_value("tester")
        other = page.context.new_page()
        other.goto(batch_workspace + "/ui/", wait_until="domcontentloaded")
        _open_workspace_page(other, "media-knowledge", "visual-review")
        expect(
            other.locator("#visual-batch-review").get_by_label(
                "Batch reviewer (required)", exact=True
            )
        ).to_have_value("")
        other.close()
        page.reload(wait_until="domcontentloaded")
        _open_workspace_page(page, "media-knowledge", "visual-review")
        expect(batch.get_by_label("Batch reviewer (required)", exact=True)).to_have_value("")
        expect(batch.get_by_label("Batch reason (required)", exact=True)).to_have_value("")
        browser.close()


@pytest.mark.parametrize(
    "kind,page_id,decision,count",
    [
        ("entity", "entity-review", "Create each proposed entity", 3),
        ("claim", "claim-review", "Approve", 2),
    ],
)
def test_entity_and_claim_batch_controls(batch_workspace, kind, page_id, decision, count):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1500, "height": 1050})
        page.goto(batch_workspace + "/ui/", wait_until="domcontentloaded")
        _open_workspace_page(page, "review-validation", page_id)
        page.get_by_label("Run", exact=True).filter(visible=True).click()
        page.get_by_role("option").filter(
            has_text="EntitySample.md" if kind == "entity" else "ClaimSample.md"
        ).last.click()
        batch = page.locator(f"#{kind}-batch-review")
        table = page.locator(f"#{kind}-review-task-table label.checkbox-container").filter(
            has_not_text="Toggle all:"
        )
        expect(table.get_by_role("checkbox")).to_have_count(count, timeout=15000)
        if kind == "entity":
            table.get_by_role("checkbox").nth(0).check()
            table.get_by_role("checkbox").nth(1).check()
            choose(batch, "Batch decision", "Link to the same candidate")
            batch.get_by_label("Common candidate entity", exact=True).click()
            expect(batch.get_by_role("option")).to_have_count(1)
            page.keyboard.press("Escape")
            table.get_by_role("checkbox").nth(2).check()
            expect(batch.get_by_label("Common candidate entity", exact=True)).to_have_value("")
        batch.get_by_role("button", name="Select all pending tasks in this view").click()
        choose(batch, "Batch decision", decision)
        batch.get_by_label("Batch reviewer (required)", exact=True).fill("tester")
        batch.get_by_label("Batch reason (required)", exact=True).fill("checked source")
        batch.get_by_role("checkbox").check()
        button = batch.get_by_role("button", name="Submit batch review", exact=True)
        expect(button).to_be_enabled()
        button.click()
        expect(batch).to_contain_text(f"Succeeded {count}; failed 0", timeout=20000)
        expect(table.get_by_role("checkbox", checked=True)).to_have_count(0)
        expect(batch.get_by_label("Batch reason (required)", exact=True)).to_have_value(
            "checked source"
        )
        browser.close()
