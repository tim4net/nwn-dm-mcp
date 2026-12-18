#!/usr/bin/env python3
"""Save/export witness surface (#280, Batch 0 desk pin).

Desk verdict: no mid-session export verb exists; the
supported contract is logout-only persistence via
player_disconnect, and the owed flip evidence is a
vault .bic diff (docs/save-export-logout-last.md).
That diff was not executable from the dump surface:
tools/gff_dump.py rendered every List as count plus
element field NAMES only, so the three checklist
families were invisible or ambiguous in a diff --
ItemList/Equip_ItemList showed no Tag, TemplateResRef
or StackSize (a stack-size-only mutation changed
nothing in the dump at all), and ClassList nested
MemorizedListN/KnownListN Spell and Ready values
never rendered. Location scalars (AreaId, X/Y/Z
position, orientation, NWNX_POS) already rendered.

These pins keep every checklist value in the dump,
while nested Struct contents (item VarTable, which
carries owner stamps) stay label-only per the
docs/bic-dumps/DIFF-NOTES.md hygiene rule.

Fixtures are shipped vault files: legalplayer1.bic
(15 carried items, 3 equipped) and
glimmer-20261207-0011.bic (wizard, MemorizedList1
holds Spell 24 Ready 1).

Run: python3 tests/test_save_export_witness_surface.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gff_dump import GFF, Dumper  # noqa: E402


def dump(name):
    path = os.path.join(ROOT, "fixtures/bic", name)
    with open(path, "rb") as fh:
        return Dumper(GFF(fh.read())).dump()


def main():
    text = dump("legalplayer1.bic")
    # Inventory family: each carried/equipped item is
    # one diffable line naming Tag, TemplateResRef and
    # StackSize, so a pickup/drop/stack mutation diff
    # names the item, not just a count delta.
    assert "ItemList [List] count=15" in text, text
    assert "Tag='BloodstainedNote'" in text, text
    assert "TemplateResRef='bloodstainednote'" in text, text
    assert "Tag='NW_WBLMS001'" in text, text
    assert "Equip_ItemList [List] count=3" in text, text
    assert "Tag='x3_it_pchide'" in text, text
    assert text.count("StackSize=") >= 18, text
    # Location family already rendered; pin it so the
    # checklist cannot regress.
    assert "AreaId [DWORD] = 6533" in text, text
    assert "XPosition [FLOAT] = 37.805759" in text, text
    assert "NWNX_POS [CExoString] = ''" in text, text
    # Item VarTable renders count only: its entries
    # carry owner stamps (DIFF-NOTES rule), so neither
    # the stamp name nor its value may reach a dump.
    assert "VarTable=<list count=" in text, text
    assert "VarTable=[" not in text, text

    wiz = dump("glimmer-20261207-0011.bic")
    # Memorized family: nested ClassList spell lists
    # render Spell and Ready per entry, so a
    # memorize/rest/cast mutation diff is visible.
    assert "MemorizedList1=[Spell=24 Ready=1" in wiz, wiz
    assert "MemorizedList0=[Spell=100 Ready=1" in wiz, wiz
    assert "KnownList1=[Spell=102" in wiz, wiz
    assert "Class=10" in wiz, wiz
    print("test_save_export_witness_surface: PASS")


if __name__ == "__main__":
    main()
