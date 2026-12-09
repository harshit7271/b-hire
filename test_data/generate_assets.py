"""Generate minimal valid upload assets (.pdf, .docx, .png, .jpeg) for Playwright file uploads."""

from pathlib import Path
import struct
import zipfile
import zlib

TEST_DATA_DIR = Path(__file__).resolve().parent

_MINIMAL_PDF = b"""%PDF-1.4
1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj
2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj
3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj
4 0 obj << /Length 44 >> stream
BT /F1 14 Tf 72 720 Td (BlingHire Test Document) Tj ET
endstream endobj
5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj
xref
0 6
0000000000 65535 f 
0000000009 00000 n 
0000000058 00000 n 
0000000115 00000 n 
0000000241 00000 n 
0000000335 00000 n 
trailer << /Size 6 /Root 1 0 R >>
startxref
405
%%EOF
"""

_MINIMAL_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010101004800480000"
    "ffdb004300030202030202030303030403030405"
    "0805050404050a070706080c0a0c0c0b0a0b0b0d"
    "0e12100d0e110e0b0b1016101113141515150c0f"
    "171816141812141514ffc0000b08000100010101"
    "1100ffc400140001000000000000000000000000"
    "00000009ffc40014100100000000000000000000"
    "000000000000ffda0008010100003f00d2cf20ffd9"
)


def _build_minimal_png() -> bytes:
    signature = b"\x89PNG\r\n\x1a\n"

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\xff\x00")
    return signature + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _write_minimal_docx(target: Path) -> None:
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>BlingHire Automated Test Document</w:t></w:r></w:p></w:body>"
        "</w:document>"
    )
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)


def generate_all(output_dir: Path = TEST_DATA_DIR) -> list[Path]:
    """Ensure all sample upload assets exist in output_dir and return their paths."""
    output_dir.mkdir(parents=True, exist_ok=True)

    pdf_files = [
        "sample_resume.pdf",
        "sample_diploma.pdf",
        "sample_void_cheque.pdf",
    ]
    created: list[Path] = []
    for name in pdf_files:
        path = output_dir / name
        path.write_bytes(_MINIMAL_PDF)
        created.append(path)

    png_path = output_dir / "sample_id_image.png"
    png_path.write_bytes(_build_minimal_png())
    created.append(png_path)

    jpeg_path = output_dir / "sample_photo.jpeg"
    jpeg_path.write_bytes(_MINIMAL_JPEG)
    created.append(jpeg_path)

    docx_path = output_dir / "sample_employment_cert.docx"
    _write_minimal_docx(docx_path)
    created.append(docx_path)

    return created


if __name__ == "__main__":
    paths = generate_all()
    for p in paths:
        print(f"Created: {p.name} ({p.stat().st_size} bytes)")
