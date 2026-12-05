#!/usr/bin/env python3
"""Adds Sega Card Reader (HCV-1000) support to melonDS-android-lib.

Usage: python3 apply_lib_patch.py <path-to-melonDS-android-lib>
Fails loudly (non-zero exit) if any anchor can't be found.
"""
import re
import sys
from pathlib import Path

lib = Path(sys.argv[1])
src = lib / "src"
if not src.is_dir():
    sys.exit(f"ERROR: {src} not found (is the submodule checked out?)")


def read(p):
    return p.read_text(encoding="utf-8")


def write(p, s):
    p.write_text(s, encoding="utf-8")


def insert_before(text, pattern, block, what):
    m = re.search(pattern, text, flags=re.M)
    if not m:
        sys.exit(f"ERROR: anchor not found for {what}: {pattern}")
    return text[: m.start()] + block + text[m.start():]


# ---------------------------------------------------------------- GBACart.h
h_path = src / "GBACart.h"
h = read(h_path)
if "SegaCardReader" in h:
    sys.exit("ERROR: GBACart.h already patched")

h, n = re.subn(r"(GuitarGrip\s*=\s*0x205,)", r"\1\n        SegaCardReader = 0x206,", h, count=1)
if n != 1:
    sys.exit("ERROR: CartType::GuitarGrip anchor not found in GBACart.h")

h = insert_before(
    h,
    r"^\s*// possible inputs for GBA carts that might accept user input",
    """// CartSegaCardReader -- Sega Card Reader HCV-1000 (Mushiking, Oshare Majo Love and Berry, ...)
class CartSegaCardReader : public CartCommon
{
public:
    CartSegaCardReader(void* userdata);
    ~CartSegaCardReader() override;

    void Reset() override;
    void DoSavestate(Savestate* file) override;

    u16 ROMRead(u32 addr) const override;
    u8 SRAMRead(u32 addr) override;
    void SRAMWrite(u32 addr, u8 val) override;

    // Loads the card code into the reader and marks the scan as finished
    void SwipeCard(const char* code, u32 length);

private:
    void* UserData;
    u8 Cnt = 0;       // HCV_CNT  @ 0x0A000000
    u8 Data[16];      // HCV_DATA @ 0x0A000010..1F
};

""",
    "CartSegaCardReader class",
)

h = insert_before(
    h,
    r"^\s*void SetOpenBusDecay\(u16 val\) noexcept",
    """    /// Swipes a card through the Sega Card Reader, if that is what's inserted.
    void SwipeCard(const char* code, u32 length) noexcept;

""",
    "GBACartSlot::SwipeCard declaration",
)
write(h_path, h)

# -------------------------------------------------------------- GBACart.cpp
c_path = src / "GBACart.cpp"
c = read(c_path)
if "CartSegaCardReader" in c:
    sys.exit("ERROR: GBACart.cpp already patched")

if "#include <algorithm>" not in c:
    c = c.replace("#include <assert.h>", "#include <algorithm>\n#include <assert.h>", 1)

c = insert_before(
    c,
    r"^GBACartSlot::GBACartSlot\(",
    """CartSegaCardReader::CartSegaCardReader(void* userdata) :
    CartCommon(SegaCardReader),
    UserData(userdata)
{
    Reset();
}

CartSegaCardReader::~CartSegaCardReader() = default;

void CartSegaCardReader::Reset()
{
    Cnt = 0;
    memset(Data, 0x5F, sizeof(Data));   // '_'
}

void CartSegaCardReader::DoSavestate(Savestate* file)
{
    CartCommon::DoSavestate(file);

    file->Var8(&Cnt);
    file->VarArray(Data, sizeof(Data));
}

u16 CartSegaCardReader::ROMRead(u32 addr) const
{
    addr &= 0x01FFFFFE;

    // Detection area: even bytes = 0xF0 | ((a & 0x1F) >> 1), odd bytes = 0xFD
    if (addr < 0x00020000)
        return (0xFD << 8) | (0xF0 | ((addr & 0x1F) >> 1));

    return 0xFFFF;
}

u8 CartSegaCardReader::SRAMRead(u32 addr)
{
    addr &= 0xFFFF;

    if (addr == 0x0000) return Cnt;
    if (addr >= 0x0010 && addr <= 0x001F) return Data[addr & 0xF];

    return 0xFF;
}

void CartSegaCardReader::SRAMWrite(u32 addr, u8 val)
{
    addr &= 0xFFFF;

    if (addr == 0x0000)
        Cnt = val & 0x83;
}

void CartSegaCardReader::SwipeCard(const char* code, u32 length)
{
    memset(Data, '_', sizeof(Data));
    memcpy(Data, code, std::min<u32>(length, sizeof(Data)));
    Cnt &= ~0x80;   // same as HCV1000_setReady()
}

""",
    "CartSegaCardReader implementation",
)

c = insert_before(
    c,
    r"^\s*default:\s*\n\s*Log\(LogLevel::Warn,\s*\"GBACart: !! invalid addon type",
    """    case GBAAddon_SegaCardReader:
        cart = std::make_unique<CartSegaCardReader>(userdata);
        break;

""",
    "LoadAddon case",
)

c = insert_before(
    c,
    r"^void GBACartSlot::SetSaveMemory\(",
    """void GBACartSlot::SwipeCard(const char* code, u32 length) noexcept
{
    if (Cart && Cart->Type() == GBACart::SegaCardReader)
        static_cast<CartSegaCardReader*>(Cart.get())->SwipeCard(code, length);
}

""",
    "GBACartSlot::SwipeCard implementation",
)
write(c_path, c)

# ------------------------------------------------- GBAAddon_* enum constant
done = False
for f in sorted(list(src.rglob("*.h")) + list(src.rglob("*.hpp"))):
    lines = read(f).split("\n")
    for i, line in enumerate(lines):
        if re.match(r"^\s*GBAAddon_GuitarGrip\b[^;()]*$", line):
            start = i
            while start >= 0 and "enum" not in lines[start]:
                start -= 1
            end = i
            while end < len(lines) and "}" not in lines[end]:
                end += 1
            if start < 0 or end >= len(lines):
                continue
            last = end - 1
            while not lines[last].strip():
                last -= 1
            if not lines[last].rstrip().endswith(","):
                lines[last] = lines[last].rstrip() + ","
            indent = re.match(r"^\s*", lines[last]).group(0)
            lines.insert(last + 1, f"{indent}GBAAddon_SegaCardReader,")
            write(f, "\n".join(lines))
            print(f"Added GBAAddon_SegaCardReader to {f}")
            done = True
            break
    if done:
        break
if not done:
    sys.exit("ERROR: could not find the GBAAddon_* enum (GBAAddon_GuitarGrip)")

print("melonDS-android-lib patched OK")
