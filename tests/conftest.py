import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lab import db, seed  # noqa: E402


@pytest.fixture()
def conn(tmp_path):
    connection = db.connect(tmp_path / "borrow.db")
    db.init_schema(connection)
    seed.seed(connection)
    yield connection
    connection.close()


@pytest.fixture()
def handover_open():
    """交接时点仍在外的 7 件，依据借用登记簿里点收两栏为空的行。"""
    return ["DK-01", "DK-06", "MT-01", "RB-03", "TH-04", "UG-02", "US-04"]
