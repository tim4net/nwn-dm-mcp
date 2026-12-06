#!/usr/bin/env python3
"""Build a fresh level-1 character .bic from a fixture
template.

There is no character-generation protocol on the wire
(CHARGEN_RESEARCH.md): the client builds the character
locally and uploads the finished .bic with (02, 0x13).
This tool is the local builder for that upload. It
starts from a known-legal level-1 template .bic (a
fixture that already passes the server's
ValidateCharacter) and changes only what a new
character needs:

  --first NAME / --last NAME
      Replace the language-0 entry of the root
      FirstName / LastName CExoLocString. Any length:
      the new LocString payload is appended to the
      field-data block and the field is repointed (the
      append-and-shift mechanics of gff_edit's --tag);
      other language entries and the strref are kept.

  --class ID
      Set the character's class: ClassList[0].Class and
      LvlStatList[0].LvlStatClass are patched to ID and
      ClassLevel is held at 1. NOTE: this changes the
      class id only - it does not rebuild the template's
      skill ranks, feats or spell data for the new
      class, so a class the template's build does not
      legally support can still be refused by the
      server's ELC validation. The server is the judge;
      the builder guarantees structure, not legality.

  --tag VALUE
      Set the root Tag (gff_edit's --tag mechanics).

Experience and Gold are always reset to 0 and the
item lists (ItemList, Equip_ItemList) are emptied:
a new character starts at level 1 with no banked XP,
no imported wealth, and no gear (a played template
otherwise carries all three into the "new"
character). The server's new-character validation
refuses each outright - CharacterFail StrRefs 9176
"Server disallowed experience", 9175 "Server
disallowed gold", and 9174 "Server disallowed an
item", all hit live on the spike 2026-12-04 - so
none of this is cosmetic. Everything else -
abilities, skill ranks, feats - is the template's,
on the principle that the template is a legal
level-1 build and minimal edits keep it one.

The template must be a single-class level-1 character
(ClassList and LvlStatList with exactly one entry
each); anything else is refused rather than guessed at.

Usage:
    python3 bic_builder.py <template.bic> <out.bic> \
        --first NAME [--last NAME] [--class ID] \
        [--tag VALUE]

Every change is verified by re-parsing the written
file (names, class, XP, and the file's struct / field /
label counts against the template's).
"""

import struct
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from gff_dump import GFF  # noqa: E402
from gff_edit import Editor, parse_path  # noqa: E402


class Builder(Editor):
    """gff_edit.Editor plus any-length LocString names."""

    def _append_field_data(self, payload):
        """Append payload at the end of the field-data
        block, shifting the two later sections, and
        return the payload's offset within the block.
        Same mechanics as Editor.set_tag."""
        g = self.gff
        insert_at = g.field_data_off + g.field_data_count
        self.data[insert_at:insert_at] = payload
        shift = len(payload)
        struct.pack_into("<I", self.data, 36,
                         g.field_data_count + shift)
        struct.pack_into("<I", self.data, 40,
                         g.field_indices_off + shift)
        struct.pack_into("<I", self.data, 48,
                         g.list_indices_off + shift)
        self.gff = GFF(bytes(self.data))
        return g.field_data_count

    def set_name(self, field_label, new_name):
        """Replace the language-0 entry of a root
        CExoLocString field, keeping the strref and any
        other language entries. Any byte length."""
        g = self.gff
        fields = self._fields(0)
        if field_label not in fields:
            raise KeyError("no %s field" % field_label)
        fi, ftype, doo = fields[field_label]
        if ftype != 12:
            raise TypeError("%s is not a CExoLocString"
                            % field_label)
        strref, subs = g.locstring_value(doo)
        old = next((t for lang, t in subs if lang == 0),
                   None)
        entries = []
        replaced = False
        for lang, text in subs:
            if lang == 0:
                entries.append((lang, new_name))
                replaced = True
            else:
                entries.append((lang, text))
        if not replaced:
            entries.insert(0, (0, new_name))
        body = struct.pack("<II", strref, len(entries))
        for lang, text in entries:
            raw = text.encode("utf-8")
            body += struct.pack("<II", lang, len(raw)) + raw
        payload = struct.pack("<I", len(body)) + body
        new_off = self._append_field_data(payload)
        struct.pack_into("<I", self.data, self._rec_off(fi),
                         new_off)
        self.gff = GFF(bytes(self.data))
        self.changes.append(("name", field_label, old,
                             new_name))
        return old


def build_character(template, first_name, last_name="",
                    class_id=None, tag=None):
    """Return the bytes of a fresh level-1 character
    built from the template .bic bytes. See the module
    docstring for what is and is not changed."""
    ed = Builder(template)
    g = ed.gff
    root = ed._fields(0)

    def list_len(label):
        _fi, ftype, doo = root[label]
        if ftype != 15:
            raise TypeError("%s is not a list" % label)
        return len(g.list_struct_indices(doo))

    if list_len("ClassList") != 1 \
            or list_len("LvlStatList") != 1:
        raise ValueError(
            "template must be single-class level 1 "
            "(ClassList and LvlStatList with one entry "
            "each); refusing to guess at a level reset")
    _fi, _ft, doo = root["ClassList"]
    first_class = g.list_struct_indices(doo)[0]
    lvl = ed.gff.scalar_value(
        *ed._fields(first_class)["ClassLevel"][1:])
    if lvl != 1:
        raise ValueError("template ClassLevel is %d, not 1"
                         % lvl)

    ed.set_name("FirstName", first_name)
    ed.set_name("LastName", last_name)
    if class_id is not None:
        ed.set_scalar("ClassList[0].Class", int(class_id))
        ed.set_scalar("LvlStatList[0].LvlStatClass",
                      int(class_id))
    ed.set_scalar("Experience", 0)
    ed.set_scalar("Gold", 0)
    if tag is not None:
        ed.set_tag(tag)
    # A fresh upload must arrive itemless (StrRef 9174,
    # see the docstring): empty the item lists last,
    # after every append-style edit, so the list-indices
    # rebuild is the final structural change.
    present = {label for _fi, label, _doo, _m
               in ed._all_list_fields()}
    for label in ("ItemList", "Equip_ItemList"):
        if label in present:
            ed.empty_lists(label)

    # Verify against a fresh parse: names, XP, class and
    # the file's shape (struct/field/label counts move
    # only by appended field data, never by structure).
    g2 = GFF(bytes(ed.data))
    root2 = Builder.__new__(Builder)
    root2.gff = g2
    root2.data = ed.data
    f2 = root2._fields(0)
    for label, want in (("FirstName", first_name),
                        ("LastName", last_name)):
        _sr, subs = g2.locstring_value(f2[label][2])
        got = next((t for lang, t in subs if lang == 0),
                   None)
        if got != want:
            raise AssertionError("%s reads %r, want %r"
                                 % (label, got, want))
    fi, ftype, doo = f2["Experience"]
    if g2.scalar_value(ftype, doo) != 0:
        raise AssertionError("Experience was not zeroed")
    fi, ftype, doo = f2["Gold"]
    if g2.scalar_value(ftype, doo) != 0:
        raise AssertionError("Gold was not zeroed")
    for label in ("ItemList", "Equip_ItemList"):
        if label in f2:
            _fi, _ft, doo = f2[label]
            if len(g2.list_struct_indices(doo)) != 0:
                raise AssertionError("%s was not emptied"
                                     % label)
    if class_id is not None:
        fi, ftype, doo = root2.resolve(
            parse_path("ClassList[0].Class"))
        if g2.scalar_value(ftype, doo) != int(class_id):
            raise AssertionError("class was not set")
    if (g2.struct_count, g2.field_count, g2.label_count) \
            != (g.struct_count, g.field_count,
                g.label_count):
        raise AssertionError("file structure changed")
    return bytes(ed.data)


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = argv[1], argv[2]
    opts = {}
    i = 3
    while i < len(argv):
        op = argv[i]
        if op in ("--first", "--last", "--class", "--tag"):
            opts[op[2:]] = argv[i + 1]
            i += 2
        else:
            print("unknown option %r" % op, file=sys.stderr)
            return 2
    if "first" not in opts:
        print("--first is required", file=sys.stderr)
        return 2
    with open(src, "rb") as fh:
        template = fh.read()
    out = build_character(
        template, opts["first"], opts.get("last", ""),
        class_id=int(opts["class"], 0) if "class" in opts
        else None,
        tag=opts.get("tag"))
    with open(dst, "wb") as fh:
        fh.write(out)
    print("wrote %s (%d bytes) from %s: %s %s, class %s, "
          "XP 0" % (dst, len(out), src, opts["first"],
                    opts.get("last", ""),
                    opts.get("class", "(template)")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
