"""Factions as Project Reality calls them: the codes of Factions/faction_init.con with the names players see in the game.

The codes differ from what BF2 and its editor use. In PR "us" is the Marine Corps and "usa" the Army, insurgents are
"meinsurgent", the militia is "chinsurgent", and a map does not name kits by hand but runs faction_init.con.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

KINDS = {"sp": "CO-OP", "night": "night", "para": "paratroopers", "ziptie": "zip ties", "iron": "iron sights", "vehicles": "vehicle warfare"}
ERA = {"82": "1982", "90": "1990s", "41": "1941", "early": "early war"}


def _names(mod: Path) -> dict[str, str]:
    out = {}
    for n in ("z_bf2.utxt", "pr.utxt"):
        f = mod / "localization" / "english" / n
        if f.exists():
            b = f.read_bytes()
            t = b.decode("utf-16", "replace") if b[:2] in (b"\xff\xfe", b"\xfe\xff") else b.decode("utf-8", "replace")
            out.update({k.lower(): re.sub(r"[\x00-\x1f]", "", v).strip() for k, v in re.findall(r"(?m)^ARMY_(\S+)[ \t]+(.+?)[ \t]*\r?$", t)})
    return out


@lru_cache(4)
def table(mod: Path) -> dict[str, str]:
    """Code -> name, e.g. us_ziptie_iron -> United States Marine Corps, zip ties, iron sights. In order of the names."""
    f = next((mod / d / "faction_init.con" for d in ("factions", "Factions") if (mod / d / "faction_init.con").exists()), None)
    if f is None:
        return {}
    names, out = _names(mod), {}
    for code, body in re.findall(r'(?is)if v_arg2 == "(\w+)"(.*?)(?=elseif|\Z)', f.read_text("latin-1")):
        team = re.search(r'(?i)setTeamName\s+v_arg1\s+"(\w+)"', body)
        base, *kinds = code.lower().split("_")
        name = names.get(team[1].lower() if team else base) or (team[1] if team else base.upper())
        era = next((v for k, v in ERA.items() if base.endswith(k)), "")
        more = (["Vietnam"] if base.startswith("vn") else ["World War II"] if base.startswith("ww2") else []) + ([era] if era else [])
        out[code] = ", ".join([name] + more + [KINDS.get(k, k) for k in kinds])
    return dict(sorted(out.items(), key=lambda i: (i[1].split(",")[0], i[0].count("_"), i[1])))


def label(mod: Path, code: str) -> str:
    n = table(Path(mod)).get(code)
    return f"{n} ({code})" if n else code
