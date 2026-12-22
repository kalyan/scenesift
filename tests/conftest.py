import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vsa.config import load_config  # noqa: E402
from vsa.db import DB  # noqa: E402


@pytest.fixture
def cfg(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("data_dir: data\nsample_fps: 5\ndescribe: {enabled: true}\nfaces: {enabled: true}\n")
    return load_config(p)


@pytest.fixture
def db(cfg):
    return DB(Path(cfg["data_dir"]) / "test.db")
