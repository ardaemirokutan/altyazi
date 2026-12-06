from textproc import Stabilizer, clean_line, clean_text, split_speaker


def run(stab, seq, dt=0.25):
    out = []
    for i, text in enumerate(seq):
        out += stab.feed(text, i * dt)
    return out


def test_daktilo_kismi_hal_gonderilmez():
    full = "We got to trust him. I mean, he swapped the plates."
    typing = [full[:n] for n in range(8, len(full) + 1, 8)] + [full] * 3
    ev = run(Stabilizer(800), typing)
    assert ev == [("sub", full)]


def test_titreme_tek_altyazi():
    a = "Remind me who set us up with Moses again?"
    flick = [a, a.replace("Moses", "Mbses"), a, a.replace("?", ""), a, a, a.replace("me", "rne"), a]
    ev = run(Stabilizer(800), flick)
    assert ev == [("sub", a)]


def test_tek_kare_kacirma_clear_uretmez_ama_kaybolunca_clear():
    a = "Hey, babe, what you doing? You busy?"
    ev = run(Stabilizer(800), [a, a, a, "", a, a, "", "", "", ""])
    assert ev == [("sub", a), ("clear", None)]


def test_altyazi_degisince_yenisi_gelir_ve_ayni_tekrar_cevrilmez():
    a, b = "Brian's shutting down.", "What?"
    ev = run(Stabilizer(800), [a] * 4 + [b] * 4 + [b] * 4)
    assert ev == [("sub", a), ("sub", b)]


def test_bitmemis_cumle_uzun_bekler():
    a = "I know you can hear me, and I want you to know"
    s = Stabilizer(800)
    assert s.feed(a, 0) == [] and s.feed(a, 0.5) == []
    assert s.feed(a, 0.8) == [("sub", a)]


def test_konusmaci():
    assert split_speaker("LUCIA: Get its ass, Lu.") == ("Lucia", "Get its ass, Lu.")
    assert split_speaker("Jason: Shut up.") == ("Jason", "Shut up.")
    assert split_speaker("In Spanish: Come in, bro!") == (None, "In Spanish: Come in, bro!")
    assert split_speaker("Wait: what?") == (None, "Wait: what?")
    assert split_speaker("Look: I told you.")[0] is None
    assert split_speaker("CAL: Dude.") == ("Cal", "Dude.")
    assert split_speaker("Hello?") == (None, "Hello?")


def test_gurultu_gercek_ornekler(history):
    by_src = {e["source"]: e for e in history}
    assert clean_text("E07\nHe did us a solid then.".split("\n")) == "He did us a solid then."
    assert clean_line("|") == "" and clean_line("E07") == "" and clean_line("x") == ""
    assert clean_line("Hey, babe", score=0.3) == ""
    # örnek kayıtlarda yalnız 'E07' satırı atılmalı, başka hiçbir gerçek satır kaybolmamalı
    dropped = [ln for src in by_src for ln in src.split("\n") if not clean_line(ln)]
    assert dropped == ["E07"]


def test_kisa_son_satir_kacirilsa_da_tam_hal_yayinlanir():
    full = "Don't even fucking think about\nit!"
    trunc = "Don't even fucking think about"
    ev = run(Stabilizer(800), [full, trunc, trunc, trunc, trunc])
    assert ev == [("sub", full)]


def test_kisa_iki_satirda_son_satir_ara_sira_kacirilsa_da_yayinlanir():
    full, trunc = "Come on, do\nit!", "Come on, do"
    ev = run(Stabilizer(800), [full, full, trunc] * 13)  # ~10 sn, her 3 karede bir eksik okuma
    assert ev == [("sub", full)]

