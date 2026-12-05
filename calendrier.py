# -*- coding: utf-8 -*-
"""Calendrier républicain : équivalent grégorien d'une date GEDCOM « @#DFRENCH R@ … »,
utilisé seulement pour les calculs (années, comparaisons) ; la date écrite reste
dans son calendrier."""
import datetime
import re

FR_MONTHS = ["VEND", "BRUM", "FRIM", "NIVO", "PLUV", "VENT", "GERM", "FLOR", "PRAI",
             "MESS", "THER", "FRUC", "COMP"]
EN_MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
# 1er vendémiaire de chaque année (jour de septembre), ans I à XIV
NEW_YEAR = {1: 22, 2: 22, 3: 22, 4: 23, 5: 22, 6: 22, 7: 22, 8: 23, 9: 23, 10: 23, 11: 23,
            12: 24, 13: 23, 14: 23}


def to_gregorian(d, mon, y):
    start = datetime.date(1791 + y, 9, NEW_YEAR.get(y, 22))
    idx = FR_MONTHS.index(mon)
    return start + datetime.timedelta(days=idx * 30 + (d or 1) - 1)


def gregorian_equivalent(ged):
    """« ABT @#DFRENCH R@ 6 VENT 13 » -> « ABT 25 FEB 1805 » ; autre date inchangée."""
    if not ged or "@#DFRENCH R@" not in ged.upper():
        return ged

    def repl(m):
        day, mon, y = m.group(1), m.group(2), int(m.group(3))
        if mon:
            g = to_gregorian(int(day) if day else None, mon.upper(), y)
            return (f"{g.day} " if day else "") + f"{EN_MONTHS[g.month - 1]} {g.year}"
        return str(1791 + y)          # année républicaine seule : année de son début
    return re.sub(r"@#DFRENCH R@\s+(?:(\d{1,2})\s+)?(?:([A-Z]{4})\s+)?(\d{1,2})\b", repl,
                  ged, flags=re.I)
