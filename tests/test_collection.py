from __future__ import annotations

import pytest
from tests import conftest


@pytest.mark.parametrize("data_present,db_reachable", [(False, False), (False, True), (True, False)])
def test_collection_checks_data_and_database_independently(monkeypatch, data_present, db_reachable):
    class Item:
        def __init__(self, marker):
            self.keywords = {marker: True}
            self.markers = []

        def add_marker(self, marker):
            self.markers.append(marker)

    data_item = Item("richiede_dati")
    db_item = Item("requires_db")
    monkeypatch.setattr(conftest, "dati_presenti", lambda: data_present)
    monkeypatch.setattr(conftest, "_database_reachable", lambda: db_reachable)
    monkeypatch.setattr(conftest, "blocchi_mancanti", lambda: [])

    conftest.pytest_collection_modifyitems(None, [data_item, db_item])

    assert bool(data_item.markers) is not data_present
    assert bool(db_item.markers) is not db_reachable


def test_database_fixture_skips_without_postgres(monkeypatch):
    monkeypatch.setattr(conftest, "_database_reachable", lambda: False)
    with pytest.raises(pytest.skip.Exception, match="Postgres not reachable"):
        next(conftest.db.__wrapped__())
