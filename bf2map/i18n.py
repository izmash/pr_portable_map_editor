"""Języki programu. Teksty w kodzie są po polsku, a tłumaczenia leżą w lang/<kod>.json jako {polski: tłumaczenie}.

Język wybiera się przy starcie: zmienna BF2MAP_LANG, potem wpis „jezyk” w ustawienia.json, potem język Windows.
W kodzie: _t("tekst") albo _t("tekst {0}").format(wartość), bo f-string byłby gotowy przed tłumaczeniem.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = {"pl": "Polski", "en": "English"}


def _system() -> str:
    try:
        import ctypes
        return "pl" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x15 else "en"
    except (AttributeError, OSError):
        return "pl" if os.environ.get("LANG", "").lower().startswith("pl") else "en"


def _chosen() -> str:
    k = os.environ.get("BF2MAP_LANG", "")
    if k not in LANGUAGES:
        try:
            k = json.loads((ROOT / "ustawienia.json").read_text("utf-8")).get("jezyk", "")
        except (OSError, ValueError, AttributeError):
            k = ""
    return k if k in LANGUAGES else _system()


def table(lang: str) -> dict[str, str]:
    f = Path(__file__).parent / "lang" / f"{lang}.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else {}


LANG = _chosen()
_TABLE = table(LANG)


def _t(text: str) -> str:
    return _TABLE.get(text, text)
