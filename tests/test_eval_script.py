import json
from pathlib import Path

from scripts.evaluate import _write_results


def test_write_results_creates_report(tmp_path):
    path = _write_results([{"a": 1}], tmp_path / "out")
    assert json.loads(path.read_text()) == [{"a": 1}]


def test_write_results_falls_back_when_directory_is_unwritable(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("")  # a file where a directory is needed
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    path = _write_results([{"a": 1}], Path(blocker) / "out")
    assert path.parent == tmp_path and path.exists()
