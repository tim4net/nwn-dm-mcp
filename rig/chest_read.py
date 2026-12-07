import struct, sys, json

def parse_gff(path):
    data = open(path, "rb").read()
    (ftype, fver, struct_off, struct_count, field_off, field_count,
     label_off, label_count, fdata_off, fdata_count, findices_off,
     findices_count, lindices_off, lindices_count) = struct.unpack_from("<4s4s12I", data, 0)
    labels = []
    for i in range(label_count):
        raw = data[label_off + i * 16: label_off + (i + 1) * 16]
        labels.append(raw.split(b"\x00")[0].decode("utf-8", "replace"))
    structs = []
    for i in range(struct_count):
        stype, doff, fcount = struct.unpack_from("<III", data, struct_off + i * 12)
        structs.append((stype, doff, fcount))
    fields = []
    for i in range(field_count):
        ftype2, lab_idx, doff = struct.unpack_from("<B3xII", data, field_off + i * 12)
        fields.append((ftype2, lab_idx, doff))
    # FieldIndices/ListIndices counts are BYTE counts, not entry counts.
    field_indices = struct.unpack_from("<%dI" % (findices_count // 4), data, findices_off) if findices_count else ()
    lindices = struct.unpack_from("<%dI" % (lindices_count // 4), data, lindices_off) if lindices_count else ()

    def read_field(ftype2, doff):
        if ftype2 == 0: return doff & 0xFF
        if ftype2 == 1: return struct.unpack("<b", struct.pack("<I", doff)[:1])[0]
        if ftype2 == 2: return doff & 0xFFFF
        if ftype2 == 3:
            v = doff & 0xFFFF
            return v - 0x10000 if v >= 0x8000 else v
        if ftype2 == 4: return doff
        if ftype2 == 5:
            return doff - 0x100000000 if doff >= 0x80000000 else doff
        if ftype2 == 6: return struct.unpack_from("<Q", data, fdata_off + doff)[0]
        if ftype2 == 7: return struct.unpack_from("<q", data, fdata_off + doff)[0]
        if ftype2 == 8: return struct.unpack("<f", struct.pack("<I", doff))[0]
        if ftype2 == 9: return struct.unpack_from("<d", data, fdata_off + doff)[0]
        if ftype2 == 10:
            ln = struct.unpack_from("<I", data, fdata_off + doff)[0]
            return data[fdata_off + doff + 4: fdata_off + doff + 4 + ln].decode("utf-8", "replace")
        if ftype2 == 11:
            ln = data[fdata_off + doff]
            return data[fdata_off + doff + 1: fdata_off + doff + 1 + ln].decode("utf-8", "replace")
        if ftype2 == 12:
            total, strref, cnt = struct.unpack_from("<III", data, fdata_off + doff)
            off = fdata_off + doff + 12
            out = {"strref": strref}
            for _ in range(cnt):
                lang, ln = struct.unpack_from("<II", data, off)
                out[lang] = data[off + 8: off + 8 + ln].decode("utf-8", "replace")
                off += 8 + ln
            return out
        if ftype2 == 13:
            ln = struct.unpack_from("<I", data, fdata_off + doff)[0]
            return {"void_len": ln}
        if ftype2 == 14:
            return read_struct(doff)
        if ftype2 == 15:
            base = doff // 4
            count = lindices[base]
            return [read_struct(lindices[base + 1 + k]) for k in range(count)]
        return None

    def read_struct(idx):
        stype, doff, fcount = structs[idx]
        out = {"__type__": stype}
        if fcount == 1:
            fidx = [doff]
        else:
            base = doff // 4
            fidx = field_indices[base: base + fcount]
        for fi in fidx:
            ftype2, lab_idx, fdoff = fields[fi]
            out[labels[lab_idx]] = read_field(ftype2, fdoff)
        return out

    return read_struct(0)

git = parse_gff("/tmp/chest-read-20261207/dmfi_start_area.git")
places = git.get("Placeable List", [])
print("placeables:", len(places))
for p in places:
    tag = p.get("Tag", "")
    if tag == "CS_REST_GLOBAL_CONFIG":
        print("=== CS_REST_GLOBAL_CONFIG chest ===")
        print("TemplateResRef:", p.get("TemplateResRef"), "X/Y:", p.get("X"), p.get("Y"))
        items = p.get("ItemList", [])
        print("ItemList count:", len(items))
        for it in items:
            desc = it.get("DescIdentified") or {}
            first = (desc.get("0") or "").split("\n")[0] if isinstance(desc, dict) else ""
            print("  resref=%-18s tag=%-12s :: %s" % (it.get("TemplateResRef"), it.get("Tag"), first))
