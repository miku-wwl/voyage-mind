from __future__ import annotations

import importlib.util

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.tools.browser_control import ControlledTravelBrowser
from app.tools.browser_site import LocalSimulatedTravelSite, fixture_stays


def _has_chromium() -> bool:
    if importlib.util.find_spec("playwright") is None:
        return False
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except Exception:
            return False
        browser.close()
    return True


@pytest.mark.skipif(not _has_chromium(), reason="Optional browser extra or Chromium is not installed")
def test_isolated_browser_searches_fills_navigates_extracts_and_recovers() -> None:
    with TestClient(app) as client:
        api_response = client.get("/api/providers/simulated-stays", params={"destination": "Auckland", "nights": 2})
    assert api_response.status_code == 200
    api_rows = api_response.json()["data"]
    with LocalSimulatedTravelSite(fail_first_result=True) as site:
        result = ControlledTravelBrowser([site.origin]).search_simulated_stays(
            site.search_url, "Auckland", 2
        )
        write_requests = site.write_requests

    assert result.availability == "AVAILABLE"
    assert result.data_mode == "SIMULATED_DATA"
    assert result.attempt_count == 2
    assert result.results == [
        {
            "id": row["id"],
            "name": row["name"],
            "city": row["city"],
            "nightly_cost_minor": row["nightly_cost_minor"],
            "total_cost_minor": row["total_cost_minor"],
            "nights": row["nights"],
            "data_mode": row["data_mode"],
        }
        for row in api_rows
    ]
    assert result.results == [
        {
            "id": row["id"],
            "name": row["name"],
            "city": row["city"],
            "nightly_cost_minor": row["nightly_cost_minor"],
            "total_cost_minor": row["total_cost_minor"],
            "nights": row["nights"],
            "data_mode": row["data_mode"],
        }
        for row in fixture_stays("Auckland", 2)
    ]
    assert result.blocked_requests == 1  # The fixture's external tracker request is blocked.
    assert write_requests == 0
    assert result.error is None


def test_browser_rejects_non_loopback_and_non_allowlisted_origins_before_launch() -> None:
    browser = ControlledTravelBrowser(["http://127.0.0.1:8765"])

    with pytest.raises(ValueError, match="loopback"):
        browser.search_simulated_stays("https://example.com/search", "Auckland", 2)
    with pytest.raises(ValueError, match="allowlist"):
        browser.search_simulated_stays("http://127.0.0.1:8766/search", "Auckland", 2)
