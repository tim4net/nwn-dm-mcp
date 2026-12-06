# GFF Audit — .bic tooling vs BioWare's official Aurora GFF specification

Date: 2026-12-03. Scope: `tools/gff_dump.py` (the parser both writers build
on), `tools/gff_edit.py`, and `tools/bic_builder.py`, audited against
BioWare's official *Aurora Engine Generic File Format (GFF)* document —
the format every `.bic` character file is written in, and therefore the
format the server's `ValidateCharacter` (ELC) reads.

Method: the checklist in Part 1 was extracted from the spec text by a
bulk-reading pass (agy / Gemini 4 Neon) and then verified item by item
against the spec by the auditor; every code finding in Part 2 was checked
against both the spec text and the source. A second-engine pass (GLM 5.4)
was attempted once and could not run: the SSH path to that engine's host
did not answer its single permitted test (the 2026-12-03 tailnet proxy
outage was still in effect), so this audit is single-engine plus human
verification. No code was changed; this is an audit only.

**Headline: no divergence was found in any byte the current tools
actually write.** Every write path — inline scalar patches, the appended
CExoString (Tag), the appended CExoLocString (names), the list-indices
rebuild (prune), and the header offset/count updates that accompany them —
matches the spec. The divergences below live in the *reader* and in
writer surface the tools never exercise; they are latent traps, ordered
by what they would do to ELC acceptance if they ever fired.

## Sources

- BioWare Corp., *Aurora Engine Generic File Format (GFF)* — official
  developer documentation, PDF V1.2 document ("V3.2" format), mirrored
  at nwn.wiki and publish-01.obsidian.md (`Bioware_Aurora_GFF_Format.pdf`).
- BioWare Corp., *Aurora Engine IFO File Format* — fetched alongside;
  not audited (module.ifo is not a character-file concern for the builder).

---

## Part 1 — The .bic-writer checklist (from the spec)

### Header [§3.2]

- 56 bytes: FileType (4 chars), FileVersion (4 chars), then 12 DWORDs in
  this order: StructOffset, StructCount, FieldOffset, FieldCount,
  LabelOffset, LabelCount, FieldDataOffset, FieldDataCount,
  FieldIndicesOffset, FieldIndicesCount, ListIndicesOffset,
  ListIndicesCount.
- FileVersion is always exactly `"V3.2"`; a reader must abort on any
  other value. FileType is a programmer-defined 4-char tag, by
  convention the 3-letter extension in all caps plus a space (`"BIC "`
  by that convention; the literal is never printed in the spec).
- StructCount, FieldCount, LabelCount are **element counts**.
  FieldDataCount, FieldIndicesCount, ListIndicesCount are **byte
  counts**. (Table 3.2 governs; §3.1's prose says "number of elements"
  for all of them — see errata.)

### Field types [§2.2, Table 3.4b]

| ID | Type | Size | Complex? | Data lives |
|----|------|------|----------|------------|
| 0 | BYTE | 1 | no | inline |
| 1 | CHAR | 1 | no | inline |
| 2 | WORD | 2 | no | inline |
| 3 | SHORT | 2 | no | inline |
| 4 | DWORD | 4 | no | inline |
| 5 | INT | 4 | no | inline |
| 6 | DWORD64 | 8 | yes | Field Data Block |
| 7 | INT64 | 8 | yes | Field Data Block |
| 8 | FLOAT | 4 | no | inline |
| 9 | DOUBLE | 8 | yes | Field Data Block |
| 10 | CExoString | variable | yes | Field Data Block |
| 11 | CResRef | variable | yes | Field Data Block |
| 12 | CExoLocString | variable | yes | Field Data Block |
| 13 | VOID | variable | yes | Field Data Block |
| 14 | Struct | — | special | Struct Array (index) |
| 15 | List | — | special | List Indices Array (byte offset) |

A type is complex if it cannot fit in one DWORD [§3.4]. A Field record
is 3 DWORDs: Type, LabelIndex, DataOrDataOffset [Table 3.4a].

### Inline vs complex [§3.4]

- Simple types: the value itself sits in DataOrDataOffset; for
  sub-DWORD types, in its **first** bytes (what belongs in the unused
  upper bytes is not stated — writer's decision).
- Complex types (6, 7, 9–13): DataOrDataOffset is a **byte offset into
  the Field Data Block**.
- Struct fields (14): DataOrDataOffset is an **index into the Struct
  Array**, not an offset.
- List fields (15): DataOrDataOffset is a **byte offset into the List
  Indices Array**.

### Structs [§3.3]

- Struct record = 3 DWORDs: Type (programmer-defined ID),
  DataOrDataOffset, FieldCount. All structs are the same physical size.
- Struct 0 is the top-level struct: always present (StructCount ≥ 1),
  Type **0xFFFFFFFF**, no Label, no Field record.
- FieldCount == 1 → DataOrDataOffset is that field's index in the Field
  Array (no Field Indices entry is allocated).
- FieldCount > 1 → DataOrDataOffset is a byte offset into the Field
  Indices Array, where FieldCount consecutive DWORDs hold the field
  indices.
- FieldCount == 0 → the DataOrDataOffset value is **not stated**.

### Labels [§2.3, §3.5]

- A label is a fixed 16-CHAR array, null-padded; a full 16-character
  label has **no** null terminator.
- All labels in the Label Array are unique: identical label text shares
  one label element, file-wide, regardless of struct.
- Fields within one struct must all have distinct labels; the same label
  in two different structs is fine.
- Encoding, allowed character set, and case sensitivity: not stated.

### Field Data Block [§3.6]

- Holds the raw bytes of every complex field except Struct and List,
  which are never stored there. Header FieldDataCount is its byte size.
- Entry layout is per-type (§4). Alignment, padding, ordering, and
  sharing of identical values: not stated.

### Indices arrays [§3.7, §3.8]

- Field Indices Array: DWORDs, each an index into the Field Array.
- List Indices Array: list records packed end-to-end; each is a DWORD
  Size followed by Size DWORDs, each an **index into the Struct Array**.

### Per-type encodings [§4]

- **CExoString** [§4.4]: DWORD character count (no terminator counted),
  then exactly that many bytes, **no null terminator**. Advisory max
  length 1024 chars [§2.2]. Encoding not stated.
- **CResRef** [§4.5]: **1-byte Size** (≤ 16), then exactly Size
  characters, no terminator, stored all-lowercase (ResRefs are
  case-insensitive). Total on disk: 1 + Size bytes — *not* a fixed
  16-byte record (see errata on Table 2.2a).
- **CExoLocString** [§4.6]: DWORD Total Size = bytes in the whole
  LocString **excluding the Total Size DWORD itself**; then DWORD
  StringRef (0xFFFFFFFF = −1 = no dialog.tlk reference); then DWORD
  StringCount; then that many substrings, each: INT StringID, INT
  StringLength, that many bytes, no terminator.
  **StringID = 2 × LanguageID + Gender** (gender 0 neutral/masculine,
  1 feminine). Language IDs [Table 2.2b]: English 0, French 1, German 2,
  Italian 3, Spanish 4, Polish 5, Korean 128, Chinese Traditional 129,
  Chinese Simplified 130, Japanese 131.
- **VOID** [§4.7]: DWORD byte count, then the raw bytes.
- **DWORD64 / INT64 / DOUBLE** [§4.1–4.3]: 8 bytes, little-endian;
  DOUBLE is IEEE 754. FLOAT [§4.3] is IEEE 754, stored inline.
- **Endianness** [§3]: little-endian throughout — least significant
  byte first.

### Spec errata and open questions (verified in the text)

1. §4.9 says List data lives in the "Field Indices Array" — contradicted
   by §3.4's footnote and §3.8; the List Indices Array is correct.
2. §3.4's footnote calls list elements "offsets into the Struct Array";
   §3.8 says indices. They are indices.
3. Table 2.2a gives CResRef a size of "16" (the max character count);
   §4.5's physical format is a size byte plus characters. §4.5 governs.
4. Table 2.2a gives DWORD's range as "0 to 4294967296" — one past the
   real maximum, 4294967295.
5. Figure 3.4 labels Field Array element 0 "Field 0 (Top-Level
   Struct)", contradicting §3.4's own text and §3.3: the top-level
   struct is not a field.
6. §3.2's prose says all header values are DWORDs; FileType and
   FileVersion are 4-char strings.
7. Unstated, so a writer must decide: character encoding everywhere;
   upper bytes of DataOrDataOffset for sub-DWORD values; DataOrDataOffset
   for FieldCount == 0 structs; whether sections must be contiguous or
   in Figure 3.1's order; sharing/deduplication of field-data values.

---

## Part 2 — Code audit findings

Ordered by severity for ELC acceptance — i.e., by what happens to a
built `.bic` if the finding ever fires. Findings 1–4 are divergences
from the spec; 5–8 are spec-defined surface the code does not address.

### What matches (the write paths — verified)

- `gff_dump.GFF` parses the header as `<4s4s12I` — 56 bytes, the 12
  DWORDs in Table 3.2 order [§3.2] — and treats the two indices counts
  as byte counts and the struct/field/label counts as element counts
  [§3.2], including a code comment recording that this was verified
  against section offsets.
- `scalar_value` / `Editor.set_scalar` implement the inline rule
  exactly: payloads ≤ 4 bytes live in DataOrDataOffset's low bytes;
  8-byte scalar types are read from the Field Data Block; `set_scalar`
  refuses anything that is not an inline scalar instead of patching it
  wrong [§3.4].
- `struct_field_indices` implements the FieldCount == 1 (direct index)
  and > 1 (byte offset into Field Indices) cases [§3.3]; type 14 fields
  resolve to a Struct Array index and type 15 fields to a List Indices
  byte offset [§3.4, §4.8, §3.8].
- `Editor.set_tag` writes a CExoString as DWORD length + raw bytes with
  no terminator [§4.4], appended at the end of the Field Data Block,
  with FieldDataCount (header byte 36), FieldIndicesOffset (byte 40),
  and ListIndicesOffset (byte 48) adjusted — the correct header slots
  [§3.2].
- `Builder.set_name` rebuilds a CExoLocString with Total Size equal to
  the byte count after the size DWORD [§4.6], preserves the StringRef
  (including 0xFFFFFFFF) and every non-target substring byte-for-byte,
  and writes substring headers as (StringID, Length) pairs [Fig. 4.6b].
- `Editor.prune_lists` rebuilds the List Indices block as DWORD count +
  DWORD struct indices per list [§3.8], recomputes every list field's
  offset, and updates ListIndicesCount (header byte 52) [§3.2]. Removed
  element structs are left unreferenced in the Struct Array, which the
  spec does not prohibit.
- All multi-byte values are little-endian (`<` formats throughout) [§3].

### Finding 1 — MODERATE (latent): ResRef is modelled as a fixed 16-byte record

`gff_dump.GFF.resref_value` reads 16 bytes from the Field Data Block —
length byte, then characters, "the rest is padding" per its comment.
Spec §4.5 defines the on-disk encoding as a 1-byte Size followed by
exactly Size characters (1–17 bytes total, no padding); Table 2.2a's
"16" is the maximum character count, not a record size (erratum 3).

Consequences if it fires: a full 16-character ResRef is misread (the
reader takes only 16 of its 17 bytes, truncating the last character and
potentially returning padding garbage via the fallback path), and any
future writer built on this model would emit padded ResRefs and shift
every following field-data offset, corrupting the file for ELC.

Why it is latent, not live: neither `gff_edit` nor `bic_builder` reads
a ResRef to make a decision or writes one at all — the builder never
touches type 11. It becomes ELC-critical the moment any tool measures
field-data extents from parsed values or writes a ResRef-bearing field.

### Finding 2 — LOW: Field.Type is parsed as a byte, not a DWORD

`gff_dump.FIELD = struct.Struct("<B3xII")` reads the type as one byte
plus three skipped bytes. Table 3.4a defines Type as a full DWORD.
Equivalent on every valid file (type IDs are 0–15, so the upper bytes
are zero), but a record with garbage in the type's upper bytes would be
silently accepted as a plausible type instead of surfacing as nonsense.
Reader robustness only; no write path is affected.

### Finding 3 — LOW: LocString StringID is treated as a bare language ID

`gff_dump.locstring_value` returns the raw StringID under the name
`lang`, and both editors match entries with `lang == 0`
(`gff_edit.rename_firstname`, `bic_builder.set_name`). Per §4.6 the
stored value is 2 × LanguageID + Gender. The tools round-trip the raw
ID verbatim, and ID 0 is unambiguously English/neutral, so everything
they do today is correct — but the model is wrong: a lookup for
"French" (language 1) by ID 1 would actually land on the
English-feminine entry (ID 1), and an English-feminine entry would be
missed by a "language 0" search. A trap for the first multilingual or
gendered-name feature, not a current defect.

### Finding 4 — LOW: no FileVersion / FileType validation

Spec §3.2: a reader must abort if FileVersion is not `"V3.2"`.
`GFF.__init__` never checks `file_version` or `file_type`. The editors
will happily patch a file that is not a V3.2 GFF at all. Templates are
known fixtures, so this is a silent-failure guard worth adding rather
than a live bug.

### Finding 5 — UNADDRESSED (by design): no construction of new structure

Neither tool can create a Field, a Struct, or a Label: there is no
label-array writer (so no label creation or dedup per §3.5), no
field/struct array append, and no Field Indices allocation for a struct
crossing the FieldCount 1 → many boundary [§3.3]. `bic_builder` can
only mutate what its template already contains. This is a deliberate
design boundary, recorded here because it caps what the builder can
ever produce without a real GFF writer underneath it.

### Finding 6 — UNADDRESSED: no writers for DWORD64 / INT64 / DOUBLE / VOID / ResRef payloads

`set_scalar` refuses payloads over 4 bytes, and append-style replacement
exists only for CExoString (`set_tag`) and CExoLocString (`set_name`).
A template field of type 6, 7, 9, 11, or 13 can be carried through a
build but never changed. (For ResRef this compounds Finding 1: there
is no correct ResRef writer to fall back on.)

### Finding 7 — UNADDRESSED: string encoding is an implicit decision

Names and tags are written with `str.encode("utf-8")`. The spec never
states an encoding — its characters are 1-byte [§4.4, §4.6] (erratum 7).
For pure-ASCII text UTF-8 is byte-identical to the game's single-byte
encoding, so every current build is unaffected; any non-ASCII character
in a name would be written as a multi-byte UTF-8 sequence where the
engine's own writers emit a single-byte codepage character. Unaddressed
and untested — and the likeliest of these findings to matter in
practice, on accented names.

### Finding 8 — UNADDRESSED (minor): spec-silent corners the code decides quietly

- FieldCount == 0 structs: `struct_field_indices` falls through to the
  > 1 branch and returns an empty slice — the right result, reached by
  arithmetic (offset ÷ 4, count 0) rather than an explicit case, on a
  point the spec leaves unstated [§3.3].
- Duplicate labels within one struct (forbidden by §3.5):
  `Editor._fields` builds a dict keyed by label, so a malformed
  template's duplicate would be silently dropped instead of rejected.
- The 1024-character advisory for CExoString / LocString substrings
  [§2.2] is enforced nowhere. Harmless for names and tags.
- The `.bic` schema itself — which fields, struct IDs, and lists a
  legal character needs — is not in the spec at all [§3.3]; the tools
  inherit it from the template, which is the right approach and is
  exactly what `bic_builder`'s docstring promises ("the server is the
  judge; the builder guarantees structure, not legality").

---

## Part 3 — What to fix in bic_builder / gff_edit (in order)

1. **Fix the ResRef model in `gff_dump.resref_value`** (§4.5): read a
   1-byte Size, then Size characters; drop the fixed-16-byte assumption
   and its comment. No behaviour change for any current fixture, and it
   removes the only known wrong-bytes model in the parser before
   anything is built on it.
2. **Add a FileVersion guard** (§3.2): `GFF.__init__` should refuse a
   file whose version is not `"V3.2"` (and warn on an unexpected
   FileType), so a wrong input fails loudly at load instead of after
   patching.
3. **Rename the LocString "lang" to what it is** (§4.6): carry the raw
   StringID as `string_id`, with a helper for "the language-0,
   gender-0 entry" so the next language-aware feature starts from the
   2 × LanguageID + Gender rule instead of rediscovering it.
4. **Decide and document the name/tag encoding** (§4.4/§4.6 erratum 7):
   state in `bic_builder` whether non-ASCII names are rejected,
   transliterated, or written as UTF-8 deliberately — before an
   accented name makes the decision by accident.
5. **Parse Field.Type as a DWORD** (Table 3.4a): `"<III"` with the type
   read in full; reject type IDs above 15 on load.
6. **Make FieldCount == 0 explicit** in `struct_field_indices` (§3.3):
   return `[]` by branch, not by arithmetic, and reject duplicate
   labels within a struct in `_fields` (§3.5) instead of dropping them.
7. **Only if the builder outgrows template patching:** a real GFF
   writer (label creation with §3.5 dedup, field/struct append,
   Field Indices allocation, and payload writers for types 6, 7, 9,
   11, 13). Findings 5 and 6 are the spec for that work.
