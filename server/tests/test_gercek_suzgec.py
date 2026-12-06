"""İlk gerçek GTA VI denemesi (2026-12-06, data/cache.db): tabela/HUD/menü/kırpık parça çevrilmez, modelin açıklama
ya da uydurma cevabı gösterilmez. Örnekler gerçek OCR satırları. Ağa/API'ye istek yok."""
import numpy as np

import textproc
from conftest import FakeClient
from main import Engine
from test_inceleme3 import Ceviri, Ocr
from test_translate import make, run
from translate import Cache, build_system

U = textproc.untranslatable


def test_zaten_turkce_cevrilmez():
    assert U("Engellenen sahneye girdiğiniz için", False)
    assert U("F0 oyun deneyimi kaydı duraklatıldı.")
    assert U("Oynavan Arkadaslar")  # OCR 'Oynayan Arkadaşlar'ı Türkçe harfsiz okudu
    assert not U("Grüße, Müller!")  # tek ortak harf (ü) Türkçe sayılmaz
    assert not U("Coño de tu madre, don't even fucking think about it!")


def test_menu_ve_kayit_ekrani():
    assert U('ny unsaved progress from your current session and\nt (38%)" to be lost.')
    assert U("AUTOSAVE) AFTERNOON DELIGHT (38%)", False)


def test_yol_tabelasi():
    for t in ("183 SOUTH", "Buckskin NEXT RIGHT", "250 m", "1.2 km"):
        assert U(t, False) and U(t), t
    assert not U("Take the next right.")  # diyalogda küçük harfli yön sözcüğü


def test_kirpik_parca():
    assert U("ested") and U("each")  # tek küçük harfli kelime her alanda
    assert U("tiffed me when it was ay up. Trashed my o. They wanna get in h the Kolt boys, so", False)
    assert U("tional Ba", False)
    # ana alanda küçük harfle başlayan çok kelimeli satır gerçek diyalogdur (ilk harfi kaçan ya da devam satırı)
    assert not U("eah, we got lucky. Not like we had a lot of options around here")
    assert not U("and I will burn that shit to the ground.")
    assert not U("E07\nHe did us a solid then.") and not U("Get its ass, Lu.")


def test_kisa_buyuk_harf_tabela_yalniz_ana_alan_disinda():
    for t in ("SHARK", "ONLY", "WE'RE", "QUIT VAPING", "CALLDUTY", "ARE OF JASON", "TODAY!", "AINKILLERS"):
        assert U(t, False) and not U(t), t
    assert not U("JASON: Lucia!", False)  # konuşmacı adı tabela değil
    assert not U("STOP. NOW.", False)  # noktalı büyük harf cümle
    assert not U("Meet me at the docks.", False) and not U("Jason", False)


def test_gercek_diyalog_ve_gorev_metni_engellenmez(history):
    entries = history
    blocked = {s for e in entries if (s := textproc.clean_text(e["source"].split("\n"))) and U(s)}
    assert blocked == {"each", "Oynavan Arkadaslar"}
    assert not U("Rescue Lori") and not U("Go to Dunk's trailer and find out what happened")


def test_engellenen_ana_alan_metni_yama_cizmez(tmp_path):
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Ceviri(), ocr=Ocr(metin="AUTOSAVE) AFTERNOON DELIGHT (38%)"))
    frame = np.full((720, 1280, 3), 60, np.uint8)
    eng.settings.update({"style": {**eng.settings["style"], "placement": "cover"}})
    assert eng.process_frame(frame, 0) + eng.process_frame(frame, 1.0) == []


def test_engellenen_balon_telefonda_yama_cizmez(tmp_path):
    class TelOcr(Ocr):
        def read(self, img):
            self.rows = [(30, 20, "QUIT VAPING", 1.0, (10, 20, 150, 40)),
                         (70, 20, "Meet me at the docks.", 1.0, (10, 60, 150, 80))]
            return []
    eng = Engine(tmp_path, translator_factory=lambda s, c, l: Ceviri(), ocr=Ocr())
    eng._phone_ocr = TelOcr()
    eng.settings.update({"phone_region": {"top": .1, "bottom": .6, "left": .6, "right": .95}})
    ev = eng.process_frame(np.full((720, 1280, 3), 60, np.uint8), 0)
    assert [(k, x) for k, x, area, _ in ev if area == "phone"] == [("cover", "Meet me at the docks.")]


def _model(tmp_path, cevap, src, ctx=()):
    fc = FakeClient(cevap)
    t, s = make(tmp_path, fc)
    r = run(t.translate(src, list(ctx)))
    return r, t.cache.get(Cache.key(build_system(s), s["claude_model"], src))


def test_model_aciklamasi_gosterilmez_onbellege_yazilmaz(tmp_path):
    meta = ('The input is an OCR fragment that looks like a game UI/save notification and the context lines are '
            'cut off mid-sentence.')
    assert _model(tmp_path, meta, "183 SOUTH") == ((None, "noise"), None)
    r = _model(tmp_path / "2", "Kuzey Kelly, $2.106 (the cash amount is kept as shown)", "North Kelly Count$2,106")
    assert r == ((None, "noise"), None)


def test_kisa_girdiden_uzun_uydurma_gosterilmez(tmp_path):
    r = _model(tmp_path, "Ilerlemenizin kaydedilmemiş kısmı ve mevcut oturumunuz kaybolabilir... (%38)", "ested")
    assert r == ((None, "noise"), None)
    assert _model(tmp_path / "2", "Orospu çocukları!", "Cocksuckers!")[0] == ("Orospu çocukları!", "claude")
    assert _model(tmp_path / "3", "Lori'yi kurtar", "Rescue Lori")[0] == ("Lori'yi kurtar", "claude")


def test_baglamdaki_sayiyi_tekrarlayan_cikti_gosterilmez(tmp_path):
    ctx = ['ny unsaved progress from your current session and\nt (38%)" to be lost.']
    r = _model(tmp_path, "Bu oturumdaki kaydedilmemiş ilerlemen ve ... (%38) kaybolabilir.",
               "Watkins, Jason, Lucia 3 Members", ctx)
    assert r == ((None, "noise"), None)
    # girdideki sayı serbest; bağlamda olmayan sayı da (model 'two' -> '2' yazabilir)
    assert _model(tmp_path / "2", "38 dolar ver.", "Give me 38 bucks.", ctx)[0] == ("38 dolar ver.", "claude")
    assert _model(tmp_path / "3", "2 dakika.", "Two minutes.", ctx)[0] == ("2 dakika.", "claude")


def test_baglam_satirlari_ceviriye_eklenmez_talimati(tmp_path):
    fc = FakeClient("Jason")
    t, _ = make(tmp_path, fc)
    run(t.translate("Jason", ["Any unsaved progress will be lost."]))
    assert "never translate, repeat or add them to your reply" in fc.calls[0]["messages"][0]["content"]
