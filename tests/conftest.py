import pytest

import yf_client


@pytest.fixture(autouse=True)
def _clear_yf_info_cache():
    """yf_client memoizes `.info` per ticker for the life of the process, so
    without this a mocked payload would leak into the next test."""
    yf_client.clear_info_cache()
    yield
    yf_client.clear_info_cache()
