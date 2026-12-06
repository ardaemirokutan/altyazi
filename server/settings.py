"""Ayarlar: data/settings.json. API anahtarı okunurken maskelenir."""
import copy
import ipaddress
import json
import os
import re
from pathlib import Path

import cost

DATA_DIR = Path(os.environ.get("ALTYAZI_DATA", Path(__file__).parent / "data"))

DEFAULTS = {
    # CouchSubs'ta çalışan GTA 6 bölgesi
    "region": {"top": 0.72, "bottom": 0.95, "left": 0.22, "right": 0.78},
    "wait_ms": 800,
    "source_lang": "en",
    "target_lang": "tr",
    "engine": "claude",
    "claude_model": "claude-haiku-5-5",
    "anthropic_api_key": "",
    "game_name": "Grand Theft Auto VI",
    "instruction": "",
    "glossary": {},
    "style": {
        "font_size": 44,
        "bottom_percent": 8,
        "bg_opacity": 0.55,
        "text_color": "#FFFFFF",
        "bg_color": "#000000",
        "name_colors": {},
        "placement": "cover",  # sözleşme v3: Türkçe İngilizcenin üstüne | "fixed": alttan sabit
        # yama rengi akıştan (SDR) ölçülür; TV HDMI'yi HDR gösterince yama koyu/açık kalabilir: TV bununla çarpar
        "cover_gain": 1.0,
        "patch": "kutu",  # sözleşme v9: Kapat yaması kutu (sabit koyu kutu) | oyun (eski: oyun rengini taklit)
        "theme": "mevcut",  # sözleşme v7: TV altyazı stili mevcut | kontur | serit | sinema (genel, profilden bağımsız)
    },
    "ps5": {"host": "", "hdmi_input": ""},
    "auto_start": True,
    "hybrid": True,  # sözleşme v11: Claude beklenirken yerel çeviri önce, Claude gelince yerinde değişir
    "tv_host": "",  # sözleşme v10: yalnız bu IP kumandadan şifresiz /api/start ve /api/stop çağırabilir
    # ntfy (sunucu konusu); cost_limit_usd: aylık tahmini maliyet bunu geçince bir kez bildirim, 0 = kapalı
    "notify": {"enabled": False, "topic": "sunucu", "cost_limit_usd": 5.0},
    # sürüm 2: oyuna bağlı alanlar profillerde; üst düzey region/glossary/... etkin profilin kopyasıdır
    "phone_region": None,
    "areas": [],  # sözleşme v6: ek bölgeler [{name, region, kind, every_n}]
    "ignore": [],  # sözleşme v8: yok sayılacak OCR satırları (profil alanının kopyası)
    "profiles": {},
    "active_profile": "",
}
THEMES = ("mevcut", "kontur", "serit", "sinema")
NESTED = ("region", "style", "ps5", "notify")  # tek seviye birleştirilir; glossary ve name_colors bütün olarak değişir
PROFILE_KEYS = ("game_name", "region", "phone_region", "areas", "glossary", "instruction", "name_colors",
                "default_name_color", "ignore")
MAX_IGNORE, MAX_IGNORE_LEN = 50, 60
AREA_KINDS = ("bildirim", "kutu")
MAX_AREAS = 4
DEFAULT_PROFILE = "Varsayılan"
GTA6 = {
    "game_name": "Grand Theft Auto VI",
    "region": {"top": 0.72, "bottom": 0.95, "left": 0.22, "right": 0.78},
    "phone_region": None,  # henüz bilinmiyor, panelden seçilir
    "areas": [],
    "ignore": [],
    "glossary": {},
    "instruction": "",
    # panel adları küçük harfle saklar
    "name_colors": {"jason": "#4FD1C5", "lucia": "#FF8FAB", "cal": "#B794F6"},
    "default_name_color": "#F5B83D",
}
# yeni konuşmacıya sırayla verilir; GTA6 renklerinden ve varsayılan amber'den ayrışır
PALETTE = ("#68D391", "#63B3ED", "#FC8181", "#F6E05E", "#76E4F7", "#E2E8F0", "#9F7AEA", "#ED64A6")
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def mask_key(key: str) -> str:
    if not key:
        return ""
    return key[:3] + "..." + key[-4:] if len(key) > 10 else "***"


class Settings:
    def __init__(self, data_dir: Path = DATA_DIR):
        self.path = Path(data_dir) / "settings.json"
        self.data = copy.deepcopy(DEFAULTS)
        if self.path.exists():
            self._merge(json.loads(self.path.read_text("utf-8")), trusted=True)
        if not self.data["profiles"]:  # sürüm 1 dosyası ya da ilk açılış: mevcut ayarlar "Varsayılan" olur
            self.data["profiles"] = {DEFAULT_PROFILE: self._top_profile(), "GTA 6": copy.deepcopy(GTA6)}
        for p in self.data["profiles"].values():  # v6 öncesi profiller
            p.setdefault("areas", [])
            p.setdefault("ignore", [])
        if self.data["active_profile"] not in self.data["profiles"]:
            self.data["active_profile"] = next(iter(self.data["profiles"]))
        self._from_profile()

    def __getitem__(self, k):
        return self.data[k]

    @property
    def api_key(self) -> str:
        return self.data["anthropic_api_key"] or os.environ.get("ANTHROPIC_API_KEY", "")

    def public(self) -> dict:
        d = copy.deepcopy(self.data)
        d["anthropic_api_key"] = mask_key(d["anthropic_api_key"])
        return d

    def update(self, body: dict) -> None:
        old = copy.deepcopy(self.data)
        try:
            self._merge(body, trusted=False)
            _validate_region(self.data["region"])
            _validate_ps5(self.data["ps5"])
            _validate_notify(self.data["notify"])
            _validate_general(self.data)
            # eski istemciler üst düzey region/glossary yazar: etkin profile geçer
            self.data["profiles"][self.data["active_profile"]] = validate_profile(self._top_profile())
            self._from_profile()
        except ValueError:
            self.data = old
            raise
        self.save()

    # --- profiller ---
    def _top_profile(self) -> dict:
        d = self.data
        return {"game_name": d["game_name"], "region": dict(d["region"]), "phone_region": copy.deepcopy(d["phone_region"]),
                "areas": copy.deepcopy(d["areas"]), "ignore": list(d["ignore"]),
                "glossary": dict(d["glossary"]), "instruction": d["instruction"],
                "name_colors": dict(d["style"]["name_colors"]),
                "default_name_color": d["style"].get("default_name_color", GTA6["default_name_color"])}

    def _from_profile(self) -> None:
        p = self.data["profiles"][self.data["active_profile"]]
        for k in ("game_name", "region", "phone_region", "areas", "ignore", "glossary", "instruction"):
            self.data[k] = copy.deepcopy(p[k])
        self.data["style"]["name_colors"] = dict(p["name_colors"])
        self.data["style"]["default_name_color"] = p["default_name_color"]

    def profiles(self) -> dict:
        return {"active": self.data["active_profile"], "profiles": copy.deepcopy(self.data["profiles"])}

    def put_profile(self, name: str, body: dict) -> None:
        name = _validate_name(name)
        base = self.data["profiles"].get(name) or self._top_profile()
        self.data["profiles"][name] = validate_profile({**base, **{k: v for k, v in body.items() if k in PROFILE_KEYS}})
        if name == self.data["active_profile"]:
            self._from_profile()
        self.save()

    def delete_profile(self, name: str) -> None:
        if name not in self.data["profiles"]:
            raise KeyError(name)
        if len(self.data["profiles"]) == 1:
            raise ValueError("Son profil silinemez")
        del self.data["profiles"][name]
        if name == self.data["active_profile"]:
            self.data["active_profile"] = next(iter(self.data["profiles"]))
            self._from_profile()
        self.save()

    def auto_name_color(self, speaker: str) -> bool:
        """Etkin profilde rengi olmayan konuşmacıya paletten sıradaki rengi verir; verdiyse True."""
        nc, k = self.data["profiles"][self.data["active_profile"]]["name_colors"], speaker.strip().lower()
        if not k or len(k) > 30 or k in nc or len(nc) >= 300:
            return False
        nc[k] = next((c for c in PALETTE if c not in nc.values()), PALETTE[len(nc) % len(PALETTE)])
        self._from_profile()
        self.save()
        return True

    def activate(self, name: str) -> None:
        if name not in self.data["profiles"]:
            raise KeyError(name)
        self.data["active_profile"] = name
        self._from_profile()
        self.save()

    def _merge(self, body: dict, trusted: bool) -> None:
        for k, v in body.items():
            if k not in DEFAULTS or (not trusted and k in ("profiles", "active_profile")):  # yalnız /api/profiles
                continue
            if k == "anthropic_api_key":
                cur = self.data[k]
                # maskeli ya da boş değer gelirse eski anahtar korunur
                if not isinstance(v, str) or (not trusted and (not v.strip() or v == mask_key(cur) or "..." in v)):
                    continue
                self.data[k] = v.strip()
            elif k in NESTED and isinstance(v, dict):
                self.data[k].update({kk: vv for kk, vv in v.items() if kk in DEFAULTS[k]})
            elif k == "phone_region" and (v is None or isinstance(v, dict)):
                self.data[k] = v
            elif isinstance(v, type(DEFAULTS[k])) or (isinstance(DEFAULTS[k], int) and isinstance(v, float)):
                self.data[k] = v

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), "utf-8")
        os.chmod(tmp, 0o600)  # anahtar içeriyor
        tmp.replace(self.path)


def _validate_ps5(p: dict) -> None:
    host = p.get("host", "")
    if host:
        try:
            ok = ipaddress.ip_address(host).is_private
        except (ValueError, TypeError):
            ok = False
        if not ok:
            raise ValueError("ps5.host özel ağdaki bir IP adresi olmalı (ör. 192.168.1.54)")
    # panel ve TV sayı kullanır (1-4); 'HDMI1' biçimi de kabul edilip sayıya çevrilir
    h = p.get("hdmi_input", "")
    norm = str(h).upper().removeprefix("HDMI")
    if h in ("", None):
        p["hdmi_input"] = ""
    elif norm in ("1", "2", "3", "4"):
        p["hdmi_input"] = int(norm)
    else:
        raise ValueError("hdmi_input boş ya da HDMI1..HDMI4 olmalı")


def _validate_notify(n: dict) -> None:
    if not isinstance(n["enabled"], bool):
        raise ValueError("notify.enabled true/false olmalı")
    if not isinstance(n["topic"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", n["topic"]):
        raise ValueError("notify.topic harf, rakam, _ ve - olmalı (en çok 64)")
    c = n["cost_limit_usd"]
    if isinstance(c, bool) or not isinstance(c, (int, float)) or c < 0:
        raise ValueError("notify.cost_limit_usd 0 ya da pozitif sayı olmalı")


def _num(v, lo, hi) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and lo <= v <= hi


def _validate_general(d: dict) -> None:
    """PUT /api/settings değer denetimi (tip denetimi _merge'de): maliyet ve kararlılığı bozan değerler girmesin."""
    if d["claude_model"] not in cost.PRICES:  # bilinmeyen model maliyet sayacında yanlış fiyatla sayılırdı
        raise ValueError("claude_model şunlardan biri olmalı: " + ", ".join(cost.PRICES))
    if d["tv_host"]:
        try:
            ok = ipaddress.ip_address(d["tv_host"]).is_private
        except ValueError:
            ok = False
        if not ok:
            raise ValueError("tv_host özel ağdaki bir IP adresi olmalı (ör. 192.168.1.58)")
    if not isinstance(d["hybrid"], bool):
        raise ValueError("hybrid true ya da false olmalı")
    if d["engine"] not in ("claude", "local"):
        raise ValueError("engine claude ya da local olmalı")
    if not all(re.fullmatch(r"[a-z]{2,3}", d[k]) for k in ("source_lang", "target_lang")):
        raise ValueError("dil kodu 2-3 küçük harf olmalı (ör. en, tr)")
    if not _num(d["wait_ms"], 100, 5000):
        raise ValueError("wait_ms 100-5000 olmalı")
    st = d["style"]
    if st["placement"] not in ("cover", "fixed"):
        raise ValueError("style.placement cover ya da fixed olmalı")
    if not (_num(st["font_size"], 12, 200) and _num(st["bottom_percent"], 0, 100) and _num(st["bg_opacity"], 0, 1)):
        raise ValueError("style: font_size 12-200, bottom_percent 0-100, bg_opacity 0-1 olmalı")
    if st["theme"] not in THEMES:
        raise ValueError("style.theme şunlardan biri olmalı: " + ", ".join(THEMES))
    if st.get("patch", "kutu") not in ("kutu", "oyun"):
        raise ValueError("style.patch kutu ya da oyun olmalı")
    if not _num(st.get("cover_gain", 1.0), 0.5, 1.5):
        raise ValueError("style.cover_gain 0.5-1.5 olmalı")
    if not all(isinstance(st[k], str) and _COLOR.match(st[k]) for k in ("text_color", "bg_color")):
        raise ValueError("style renkleri #RRGGBB olmalı")


def _validate_region(r: dict) -> None:
    vals = [r.get(k) for k in ("top", "bottom", "left", "right")]
    if not all(isinstance(x, (int, float)) for x in vals):
        raise ValueError("region alanları sayı olmalı")
    t, b, l, rr = vals
    if not (0 <= t < b <= 1 and 0 <= l < rr <= 1):
        raise ValueError("region: 0 <= left < right <= 1, 0 <= top < bottom <= 1 olmalı")
    if (b - t) * 720 < 16 or (rr - l) * 1280 < 16:  # 1280x720 karede en az 16 px
        raise ValueError("region çok küçük")


def _validate_name(name: str) -> str:
    name = name.strip() if isinstance(name, str) else ""
    if not 1 <= len(name) <= 40 or "/" in name:
        raise ValueError("Profil adı 1-40 karakter olmalı, '/' içermemeli")
    return name


def validate_profile(p: dict) -> dict:
    """Profil alanlarını denetler; hatada ValueError. Eksik alan olmaz (taban profille birleşmiş gelir)."""
    if not isinstance(p.get("game_name"), str) or not isinstance(p.get("instruction"), str):
        raise ValueError("game_name ve instruction metin olmalı")
    # her çeviri isteğinin sistem talimatına girer: şişmesin (ücret)
    if len(p["game_name"]) > 100 or len(p["instruction"]) > 2000:
        raise ValueError("game_name en çok 100, instruction en çok 2000 karakter olmalı")
    if not isinstance(p.get("region"), dict):
        raise ValueError("region gerekli")
    _validate_region(p["region"])
    if p.get("phone_region") is not None:
        if not isinstance(p["phone_region"], dict):
            raise ValueError("phone_region null ya da bölge olmalı")
        _validate_region(p["phone_region"])
    areas = p.get("areas", [])
    if not isinstance(areas, list) or len(areas) > MAX_AREAS:
        raise ValueError(f"areas en çok {MAX_AREAS} bölgelik liste olmalı")
    for a in areas:
        if not isinstance(a, dict) or not isinstance(a.get("name"), str) or not 1 <= len(a["name"].strip()) <= 30:
            raise ValueError("ek bölge adı 1-30 karakter olmalı")
        if a.get("kind") not in AREA_KINDS:
            raise ValueError("ek bölge türü bildirim ya da kutu olmalı")
        n = a.get("every_n", 3)
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 30:
            raise ValueError("every_n 1-30 tam sayı olmalı")
        if not isinstance(a.get("region"), dict):
            raise ValueError("ek bölge için region gerekli")
        _validate_region(a["region"])
    if len({a["name"].strip() for a in areas}) != len(areas):
        raise ValueError("ek bölge adları farklı olmalı")
    ign = p.get("ignore", [])
    if not isinstance(ign, list) or len(ign) > MAX_IGNORE or not all(isinstance(x, str) for x in ign):
        raise ValueError(f"ignore en çok {MAX_IGNORE} metinlik liste olmalı")
    ign = list(dict.fromkeys(" ".join(x.split()) for x in ign if x.strip()))
    if any(len(x) > MAX_IGNORE_LEN for x in ign):
        raise ValueError(f"ignore maddesi en çok {MAX_IGNORE_LEN} karakter olmalı")
    for k in ("glossary", "name_colors"):
        d = p.get(k)
        if not isinstance(d, dict) or not all(isinstance(a, str) and isinstance(b, str) for a, b in d.items()):
            raise ValueError(f"{k} metin->metin sözlüğü olmalı")
        if len(d) > 300 or any(len(a) > 100 or len(b) > 100 for a, b in d.items()):
            raise ValueError(f"{k} en çok 300 girdi, her biri en çok 100 karakter olmalı")
    if not all(_COLOR.match(c) for c in [*p["name_colors"].values(), p.get("default_name_color", "")]):
        raise ValueError("renkler #RRGGBB olmalı")
    out = {k: copy.deepcopy(p[k]) for k in PROFILE_KEYS if k not in ("areas", "ignore")}
    out["ignore"] = ign
    out["areas"] = [{"name": a["name"].strip(), "kind": a["kind"], "every_n": a.get("every_n", 3),
                     "region": {e: a["region"][e] for e in ("top", "bottom", "left", "right")}} for a in areas]
    out["name_colors"] = {a.strip().lower(): b.upper() for a, b in out["name_colors"].items() if a.strip()}
    for k in ("region", "phone_region"):
        if out[k] is not None:
            out[k] = {e: out[k][e] for e in ("top", "bottom", "left", "right")}
    return out
