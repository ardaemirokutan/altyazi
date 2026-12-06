"""Sözleşme v8: yok sayılacak ifadeler + geçmiş sınırı."""
import pytest

import textproc
from settings import Settings


@pytest.fixture(autouse=True)
def temiz():
    yield
    textproc.set_ignore([])


def test_yerlesik_sayi_para_saat_yuzde_hic_cevrilmez():
    for s in ("$1,250", "12:45", "87%", "£3.50", "100", "1,000/2,000"):
        assert textproc.clean_line(s) == "", s
    assert textproc.clean_line("Press X to jump") == "Press X to jump"


def test_ignore_tum_satir_buyuk_kucuk_harf_joker():
    textproc.set_ignore(["WANTED", "press [x]", "Radio *", "*  mph", "a*b*c"])
    for s in ("wanted", "Press [X]", "radio los santos", "Radio Vice City", "45 mph", "axxbyyc", "abc"):
        assert textproc.clean_line(s) == "", s
    for s in ("Wanted level rising", "He is wanted", "Press X to jump", "Radiohead", "acb", "ab"):
        assert textproc.clean_line(s) == s, s
    textproc.set_ignore(["*"])  # yalnız joker her şeyi yutmaz
    assert textproc.clean_line("Hello") == "Hello"


def test_ignore_kotu_girdi_hizli():
    textproc.set_ignore(["*a" * 25 + "b"])
    assert textproc.clean_line("a" * 5000) == "a" * 5000


def test_ignore_tum_alanlarda_bubbles():
    textproc.set_ignore(["WANTED"])
    rows = [(10, 8, "WANTED", 0.99, (0, 5, 40, 15)), (40, 8, "Hello there", 0.99, (0, 35, 60, 45))]
    assert [b[0] for b in textproc.bubbles(rows)] == ["Hello there"]


def test_ignore_ayar_dogrulama(tmp_path):
    s = Settings(tmp_path)
    assert s["ignore"] == []
    s.put_profile("A", {"ignore": ["  WANTED ", "WANTED", "Press  [X]"]})
    assert s.profiles()["profiles"]["A"]["ignore"] == ["WANTED", "Press [X]"]
    for kotu in (["x" * 61], [str(i) for i in range(51)], "wanted", [1]):
        with pytest.raises(ValueError):
            s.put_profile("A", {"ignore": kotu})
    s.activate("A")
    assert s["ignore"] == ["WANTED", "Press [X]"]
    s.update({"ignore": ["HUD"]})  # eski/üst düzey yol etkin profile yazar
    assert s.profiles()["profiles"]["A"]["ignore"] == ["HUD"]
