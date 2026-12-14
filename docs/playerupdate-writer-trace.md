# WriteGameObjUpdate_PlayerUpdate writer trace (#39)

Source: spike server binary, objdump -d -C, function
CNWSMessage::WriteGameObjUpdate_PlayerUpdate(CNWSPlayer*,
CNWSPlayerLastUpdateObject*, CLastUpdateObject*, unsigned short)
at 0x5ab360, size 0x207d (ends 0x5ad3dd). Full disassembly:
playerupdate-writer.asm.txt beside this file.

## Header (always, in order)

- 0x5ab3d6 WriteCHAR(0x49, 8) -- the 0x49 record tag
- 0x5ab3e2 WriteOBJECTIDServer(creature oid at +0x8)
- 0x5ab3f3 WriteWORD(mask, 16) -- 4th argument, unsigned short

So the record is tag + oid + a 16-bit group mask (little-endian
on the wire), then one group body per set mask bit, written in
the dispatch order below -- NOT numeric bit order. Each group
handler jumps back to the next mask test, so bodies concatenate
in exactly this sequence. WriteBOOL goes to the bit buffer,
not the byte stream, so byte length = sum of the byte-stream
writes of the set groups only.

## Mask dispatch order (test address -> handler)

- mask 0x0001: test 0x5ab3f8 (and $1) -> 0x5acb16
- mask 0x0002: test 0x5ab402 -> 0x5acd5a
- mask 0x0008: test 0x5ab40f -> 0x5acd88
- mask 0x8000: test 0x5ab41c (cmpw $0, js) -> 0x5aceca
- mask 0x0080: test 0x5ab42a -> fallthrough 0x5ab437 (memorized spell slots)
- mask 0x0010: test 0x5ab6c0 -> 0x5acdbc
- mask 0x0020: test 0x5ab6cd -> 0x5ac761
- mask 0x0040: test 0x5ab6da -> fallthrough 0x5ab6e7 (known spell uses)
- mask 0x0400: test 0x5ab830 -> 0x5ac866
- mask 0x0004: test 0x5ab840 -> fallthrough 0x5ab84d (feats)
- mask 0x0200: test 0x5abbfe -> 0x5ac89e
- mask 0x0100: test 0x5abc0e -> fallthrough 0x5abc1e
- mask 0x2000: test 0x5abea4 -> handler follows test
- mask 0x0800: test 0x5ac0ed -> handler follows test
- mask 0x4000: test 0x5ac2e3 -> handler follows test

0x1000 is never tested in the function; a mask with only that
bit writes header only.

## Every byte-stream/bit write call site, address order

Address order is NOT wire order for the out-of-line group
handlers (0x5acb16+); use the dispatch order above to sequence
groups, and this list plus the asm for each group body. The
second Write* argument is the bit width (8/16/32, FLOAT takes
value, scale, width); WriteBYTE third argument 1 = byte stream.

- 0x5ab3d6 CNWMessage::WriteCHAR(char, int)
- 0x5ab3e2 CNWSMessage::WriteOBJECTIDServer(unsigned int)
- 0x5ab3f3 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ab579 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ab5e5 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ab604 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ab64a CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5abb10 CNWMessage::WriteWORD(unsigned short, int)
- 0x5abb37 CNWMessage::WriteCHAR(char, int)
- 0x5abb4c CNWMessage::WriteWORD(unsigned short, int)
- 0x5abb76 CNWMessage::WriteWORD(unsigned short, int)
- 0x5abbab CNWMessage::WriteWORD(unsigned short, int)
- 0x5abbd8 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5abd79 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5abe10 CNWMessage::WriteCHAR(char, int)
- 0x5abe55 CNWMessage::WriteWORD(unsigned short, int)
- 0x5abe7d CNWMessage::WriteWORD(unsigned short, int)
- 0x5abf67 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5abf91 CNWSMessage::WriteOBJECTIDServer(unsigned int)
- 0x5ac06d CNWMessage::WriteDWORD(unsigned int, int)
- 0x5ac094 CNWSMessage::WriteOBJECTIDServer(unsigned int)
- 0x5ac0a6 CNWMessage::WriteBOOL(int)
- 0x5ac0b5 CNWMessage::WriteBOOL(int)
- 0x5ac0c8 CNWMessage::WriteBOOL(int)
- 0x5ac125 CNWMessage::WriteBOOL(int)
- 0x5ac155 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac185 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac1b8 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac1d8 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac1f8 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac218 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac239 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac25a CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac27b CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac29c CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac2bd CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac2de CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac4a8 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ac4be CNWMessage::WriteWORD(unsigned short, int)
- 0x5ac4f9 CNWMessage::WriteFLOAT(float, float, int)
- 0x5ac519 CNWMessage::WriteFLOAT(float, float, int)
- 0x5ac539 CNWMessage::WriteFLOAT(float, float, int)
- 0x5ac565 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5ac58e CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac5f5 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac614 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ac65a CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ac730 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ac746 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ac757 CNWSMessage::WriteOBJECTIDServer(unsigned int)
- 0x5ac804 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ac813 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ac887 CNWSMessage::WriteGuiEffectIconsUpdate(CNWSCreature*, CExoArrayList<CEffectIconObject*
- 0x5ac97a CNWMessage::WriteBOOL(int)
- 0x5ac984 CNWMessage::WriteBOOL(int)
- 0x5ac994 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5acab5 CNWMessage::WriteBOOL(int)
- 0x5acacb CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5acae1 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5acb30 CNWMessage::WriteSHORT(short, int)
- 0x5acb44 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5acb58 CNWMessage::WriteINT(int, int)
- 0x5acb6e CNWMessage::WriteBOOL(int)
- 0x5acba5 CNWMessage::WriteWORD(unsigned short, int)
- 0x5acbe4 CNWMessage::WriteCHAR(char, int)
- 0x5acc15 CNWMessage::WriteINT(int, int)
- 0x5acc57 CNWMessage::WriteCExoString(CExoString, int)
- 0x5acc86 CNWMessage::WriteINT(int, int)
- 0x5accc8 CNWMessage::WriteCExoString(CExoString, int)
- 0x5acd2c CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5acd50 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5acd76 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5acda4 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5ace16 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ace40 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5ace65 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ace94 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5acee0 CNWMessage::WriteINT(int, int)
- 0x5acef4 CNWMessage::WriteINT(int, int)
- 0x5acf08 CNWMessage::WriteINT(int, int)
- 0x5acf2b CNWSMessage::WriteOBJECTIDServer(unsigned int)
- 0x5acf51 CNWMessage::WriteBOOL(int)
- 0x5acf77 CNWMessage::WriteWORD(unsigned short, int)
- 0x5acfa7 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5acfc4 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5acfe5 CNWMessage::WriteWORD(unsigned short, int)
- 0x5ad015 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5ad036 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ad057 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ad06d CNWMessage::WriteBOOL(int)
- 0x5ad083 CNWMessage::WriteBOOL(int)
- 0x5ad0a4 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ad14f CNWMessage::WriteBOOL(int)
- 0x5ad15c CNWMessage::WriteBOOL(int)
- 0x5ad181 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ad1c9 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ad1e7 CNWMessage::WriteBOOL(int)
- 0x5ad1f1 CNWMessage::WriteBOOL(int)
- 0x5ad272 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5ad2a0 CNWMessage::WriteDWORD(unsigned int, int)
- 0x5ad350 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ad366 CNWMessage::WriteBYTE(unsigned char, int, int)
- 0x5ad398 CNWMessage::WriteDWORD(unsigned int, int)

Total write call sites: 103.
