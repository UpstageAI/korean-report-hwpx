"""HWPX 판독기가 메모리에 올리는 ZIP 데이터의 상한."""

from ..errors import OUT_OF_SCOPE, ClassifiedValueError

# 본문 XML과 고해상도 첨부 그림을 수용하되, 문서 하나의 메모리 사용을 제한한다.
MAX_ENTRIES = 2048
MAX_ENTRY_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
READ_CHUNK_BYTES = 64 * 1024


def read_entry(archive, entry, error_message):
    """zipfile이 지원하지 않는 암호화·압축 방식에 호출자의 기존 오류 글을 붙인다."""
    try:
        return archive.read(entry)
    except RuntimeError:
        raise ClassifiedValueError(error_message, kind=OUT_OF_SCOPE) from None


def read_entries(archive):
    entries = archive.infolist()
    if len(entries) > MAX_ENTRIES:
        raise ValueError("한글 파일 안의 항목 수가 너무 많습니다.")
    if any(entry.file_size > MAX_ENTRY_BYTES for entry in entries):
        raise ValueError("한글 파일 안에 크기 제한을 넘는 항목이 있습니다.")
    if sum(entry.file_size for entry in entries) > MAX_TOTAL_BYTES:
        raise ValueError("한글 파일을 풀었을 때 전체 크기가 너무 큽니다.")

    data = {}
    total = 0
    for entry in entries:
        size = 0
        chunks = []
        with archive.open(entry) as stream:
            while chunk := stream.read(min(READ_CHUNK_BYTES, MAX_ENTRY_BYTES - size + 1, MAX_TOTAL_BYTES - total + 1)):
                size += len(chunk)
                total += len(chunk)
                if size > MAX_ENTRY_BYTES:
                    raise ValueError("한글 파일 안에 크기 제한을 넘는 항목이 있습니다.")
                if total > MAX_TOTAL_BYTES:
                    raise ValueError("한글 파일을 풀었을 때 전체 크기가 너무 큽니다.")
                chunks.append(chunk)
        data[entry.filename] = b"".join(chunks)
    return entries, data
