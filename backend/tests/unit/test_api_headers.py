import re

import pytest

from config.api_headers import DK_BASE_HEADERS, chrome_sec_ch_ua


@pytest.mark.parametrize(
    ("major", "expected"),
    [
        pytest.param(
            159,
            '"Google Chrome";v="159", "Not/A)Brand";v="8", "Chromium";v="159"',
            id="devtools-dk-nba-points-2026-12-18",
        ),
        pytest.param(
            155,
            '"Google Chrome";v="155", "Chromium";v="155", "Not(A:Brand";v="24"',
            id="github-goodnight000-api-anything-trip-json",
        ),
    ],
)
def test_chrome_sec_ch_ua_matches_real_chrome(major, expected):
    assert chrome_sec_ch_ua(major) == expected


def test_dk_sec_ch_ua_names_the_user_agent_chrome():
    major = re.search(r"Chrome/(\d+)", DK_BASE_HEADERS["User-Agent"]).group(1)
    assert f'"Google Chrome";v="{major}"' in DK_BASE_HEADERS["sec-ch-ua"]
