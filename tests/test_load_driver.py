import csv
import importlib.util
import sys
import time
from pathlib import Path

import pytest

DRIVER = Path(__file__).resolve().parents[1] / 'm2/m2-tools/load_baseline.py'
spec = importlib.util.spec_from_file_location('load_driver', DRIVER)
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


@pytest.mark.parametrize('concurrency', [5, 50, 250])
def test_lab3_concurrency_and_public_health(tmp_path, monkeypatch, concurrency):
    monkeypatch.delenv('M2_TOKEN', raising=False)
    monkeypatch.setattr(sys, 'argv', [str(DRIVER), '--base', 'http://test.invalid',
        '--concurrency', str(concurrency), '--duration', '0.1', '--warmup', '0',
        '--out-dir', str(tmp_path)])

    def successful_request(url, method, data, headers, timeout):
        assert url == 'http://test.invalid/health'
        assert 'Authorization' not in headers
        time.sleep(0.001)
        return 1.0, 200, ''

    monkeypatch.setattr(driver, 'once', successful_request)
    assert driver.main() == 0
    with (tmp_path / 'summary.csv').open() as f:
        row = next(csv.DictReader(f))
    assert int(row['concurrency']) == concurrency
    assert int(row['successes']) > 0
    assert float(row['error_rate']) == 0
    assert float(row['mean_ms']) == 1
    assert float(row['p99_ms']) == 1


def test_business_workload_requires_token(tmp_path, monkeypatch):
    monkeypatch.delenv('M2_TOKEN', raising=False)
    monkeypatch.setattr(sys, 'argv', [str(DRIVER), '--base', 'http://test.invalid',
        '--path', '/api/messages', '--out-dir', str(tmp_path)])
    with pytest.raises(SystemExit) as error:
        driver.main()
    assert error.value.code == 2
    assert not (tmp_path / 'summary.csv').exists()
