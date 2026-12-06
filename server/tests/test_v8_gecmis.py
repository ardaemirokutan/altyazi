"""Sözleşme v8: geçmiş tablosu sınırı."""
from translate import Cache


def test_gecmis_5000_satir_ovr_korunur(tmp_path):
    c = Cache(tmp_path / "c.db")
    first = c.add_history(1.0, None, "Hello", "Merhaba", "claude")
    assert c.correct(first, "Selam")
    for i in range(6200):
        c.add_history(i, None, f"line {i}", "x", "claude")
    n = c.db.execute("SELECT COUNT(*) FROM history").fetchone()[0]
    assert 5000 <= n <= 5100
    assert c.history(1)[0]["src"] == "line 6199"
    assert c.override("Hello") == "Selam"
