"""What the build makes from the program's name, version and icon: the Windows version resource of CrossPoint.exe
and the two pictures of the installer's pages. Written into installer/build; nothing in the repo is changed.
Pillow is needed for the pictures only (it is one of the console's own packages).
"""

from __future__ import annotations

from pathlib import Path

BACKGROUND_RGB = (11, 14, 20)  # #0b0e14, the window's background
COMPANY = "Applied Robotics Project II"
DESCRIPTION = "CrossPoint - operator console of the gift box packing cell"
SMALL_SIZES_PX = (55, 83, 110, 138)  # the corner picture at 100, 150, 200 and 250 % scale
LARGE_SIZES_PX = ((164, 314), (246, 471), (328, 628))  # the side picture of the last page at 100, 150 and 200 %

VERSION_INFO = """# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(filevers=({numbers}), prodvers=({numbers}), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '{company}'),
      StringStruct('FileDescription', '{description}'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('InternalName', '{name}'),
      StringStruct('OriginalFilename', '{name}.exe'),
      StringStruct('ProductName', '{name}'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def version_numbers(version: str) -> tuple[int, int, int, int]:
    parts = [int(part) for part in version.split(".")]
    return tuple((parts + [0, 0, 0, 0])[:4])  # type: ignore[return-value]


def write_version_info(target: Path, name: str, version: str) -> Path:
    numbers = ", ".join(str(number) for number in version_numbers(version))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(VERSION_INFO.format(numbers=numbers, version=version, name=name, company=COMPANY,
                                          description=DESCRIPTION), encoding="utf-8")
    return target


def write_wizard_pictures(icon: Path, folder: Path) -> tuple[list[Path], list[Path]]:
    """(small pictures, large pictures) as .bmp files: the icon on the window's background colour."""
    from PIL import Image

    folder.mkdir(parents=True, exist_ok=True)
    with Image.open(icon) as opened:  # Pillow opens the largest picture of an .ico
        mark = opened.convert("RGBA")

    def on_background(width_px: int, height_px: int, mark_px: int, top_px: int) -> "Image.Image":
        picture = Image.new("RGB", (width_px, height_px), BACKGROUND_RGB)
        scaled = mark.resize((mark_px, mark_px), Image.LANCZOS)
        picture.paste(scaled, ((width_px - mark_px) // 2, top_px), scaled)
        return picture

    small, large = [], []
    for size_px in SMALL_SIZES_PX:
        mark_px = int(size_px * 0.8)
        small.append(folder / f"wizard_small_{size_px}.bmp")
        on_background(size_px, size_px, mark_px, (size_px - mark_px) // 2).save(small[-1], "BMP")
    for width_px, height_px in LARGE_SIZES_PX:
        mark_px = int(width_px * 0.62)
        large.append(folder / f"wizard_large_{width_px}.bmp")
        on_background(width_px, height_px, mark_px, int(height_px * 0.2)).save(large[-1], "BMP")
    return small, large


def pe_subsystem(exe: Path) -> int:
    """The Subsystem field of a Windows program file: 2 is a window program (no terminal), 3 a console program."""
    data = exe.read_bytes()[:4096]
    pe_offset = int.from_bytes(data[0x3C:0x40], "little")
    if data[:2] != b"MZ" or data[pe_offset:pe_offset + 4] != b"PE\0\0":
        raise ValueError(f"{exe} is not a Windows program file")
    optional_header = pe_offset + 24
    return int.from_bytes(data[optional_header + 68:optional_header + 70], "little")
