"""Build a deterministic form layout on top of the current official template."""

from zipfile import ZipFile

from lxml import etree

from korean_report_hwpx import server
from korean_report_hwpx.format_check import HP
from sample_official import SAMPLE_OFFICIAL


def make_form(directory):
    generated = directory / "base.hwpx"
    source = directory / "template.hwpx"
    document = {
        **SAMPLE_OFFICIAL,
        "body": [
            {"type": "table", "rows": [["항목", "기재 내용"], ["신청인", ""], ["확인", "■"], ["부서", "민원실"]]},
        ],
    }
    server.build_document(document, "official", out_path=str(generated))
    with ZipFile(generated) as original, ZipFile(source, "w") as fixture:
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename == "Contents/section0.xml":
                root = etree.fromstring(data)
                label = next(node for node in root.iter(HP + "t") if node.text == "부서")
                row = next(label.iterancestors(HP + "tr"))
                row.findall(HP + "tc")[1].set("name", "부서")
                root.addprevious(etree.Comment("Original form section"))
                data = etree.tostring(root.getroottree(), encoding="UTF-8", xml_declaration=True)
            fixture.writestr(entry, data)
    generated.unlink()
    return source
