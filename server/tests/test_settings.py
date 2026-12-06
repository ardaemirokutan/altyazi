import json
import os

import pytest

from settings import Settings, mask_key


def test_maske_ve_koruma(tmp_path):
    s = Settings(tmp_path)
    s.update({"anthropic_api_key": "sk-ant-api03-SECRETVALUE-abcd"})
    pub = s.public()
    assert pub["anthropic_api_key"] == "sk-...abcd" == mask_key(s.api_key)
    assert "SECRET" not in json.dumps(pub)
    s.update({"anthropic_api_key": pub["anthropic_api_key"]})  # maskeli değer geri gelirse eskisi kalır
    s.update({"anthropic_api_key": ""})
    s.update({"game_name": "GTA 6"})  # alan yoksa da kalır
    assert s.api_key == "sk-ant-api03-SECRETVALUE-abcd"
    assert oct(os.stat(tmp_path / "settings.json").st_mode)[-3:] == "600"
    assert Settings(tmp_path).api_key == s.api_key


def test_kismi_birlestirme(tmp_path):
    s = Settings(tmp_path)
    s.update({"region": {"top": 0.7}, "style": {"name_colors": {"Lucia": "#FF00AA"}}, "glossary": {"cop": "aynasız"}})
    assert s["region"] == {"top": 0.7, "bottom": 0.95, "left": 0.22, "right": 0.78}
    assert s["style"]["font_size"] == 44 and s["style"]["name_colors"] == {"lucia": "#FF00AA"}  # v2 ekleri: küçük harf saklanır
    s.update({"glossary": {}})
    assert s["glossary"] == {}
    s.update({"bilinmeyen": 1, "wait_ms": "çok"})  # bilinmeyen alan / yanlış tip yok sayılır
    assert "bilinmeyen" not in s.data and s["wait_ms"] == 800


def test_bolge_dogrulama(tmp_path):
    s = Settings(tmp_path)
    with pytest.raises(ValueError):
        s.update({"region": {"top": 0.9, "bottom": 0.5}})
    assert s["region"]["top"] == 0.72  # hatalı güncelleme geri alınır


@pytest.mark.parametrize("bad", [
    {"claude_model": "claude-pahali-model"}, {"engine": "gpt"}, {"wait_ms": -5}, {"wait_ms": 999999999},
    {"wait_ms": True}, {"source_lang": "en; drop"}, {"style": {"font_size": 0}}, {"style": {"bg_opacity": 3}},
    {"style": {"text_color": "red"}}, {"style": {"cover_gain": 3}}, {"style": {"cover_gain": "1"}}, {"style": {"theme": "t9"}}, {"style": {"theme": 1}},
    {"instruction": "x" * 2001}, {"glossary": {f"k{i}": "v" for i in range(301)}},
])
def test_ayar_degerleri_denetlenir(tmp_path, bad):
    s = Settings(tmp_path)
    with pytest.raises(ValueError):
        s.update(bad)
    assert s["claude_model"] == "claude-haiku-5-5" and s["wait_ms"] == 800 and s["instruction"] == ""


def test_tv_stili_varsayilan_mevcut_ve_kalici(tmp_path):
    s = Settings(tmp_path)
    assert s["style"]["theme"] == "mevcut"
    s.update({"style": {"theme": "serit"}})
    assert Settings(tmp_path)["style"]["theme"] == "serit"
