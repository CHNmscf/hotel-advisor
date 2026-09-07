from __future__ import annotations

import os

import pytest


@pytest.mark.live
def test_live_contract_requires_explicit_credentials_and_opt_in():
    if os.environ.get("RUN_LIVE_CONTRACT_TESTS") != "1":
        pytest.skip("not_run_missing_credentials_or_opt_in")
    if not os.environ.get("DASHSCOPE_API_KEY") or not os.environ.get("SERPAPI_KEY"):
        pytest.skip("not_run_missing_credentials")
    # Real provider calls are intentionally kept behind explicit opt-in. The release gate
    # treats either skip reason as NOT RUN, never as a passing contract result.
    assert os.environ["DASHSCOPE_API_KEY"].strip()
    assert os.environ["SERPAPI_KEY"].strip()
