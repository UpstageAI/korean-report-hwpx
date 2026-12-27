"""HWP 입력에 필요한 CFB 저장소와 스트림을 읽는다."""

from struct import iter_unpack, unpack_from

from ..errors import OUT_OF_SCOPE, ClassifiedValueError

SIGNATURE = bytes.fromhex("d0cf11e0a1b11ae1")
FREE = 0xFFFFFFFF
END = 0xFFFFFFFE


def _invalid():
    return ValueError("손상된 HWP 복합 문서입니다(섹터 고리, 주소 또는 길이 오류).")


def _words(data):
    return [value for value, in iter_unpack("<I", data)]


class CompoundFile:
    def __init__(self, data):
        if data.startswith(b"HWP Document File V"):
            raise ClassifiedValueError("HWP 3.x 이하 문서는 지원하지 않습니다. HWP 5.x 문서를 지정하세요.", kind=OUT_OF_SCOPE)
        if len(data) < 512 or not data.startswith(SIGNATURE):
            raise _invalid()
        version, endian, shift, mini_shift = unpack_from("<4H", data, 26)
        if (version, shift) not in ((3, 9), (4, 12)) or endian != 0xFFFE or mini_shift != 6:
            raise _invalid()
        self.unit = 1 << shift
        self.data = memoryview(data)[self.unit:]
        self.count = len(self.data) // self.unit
        if not self.count:
            raise _invalid()

        dir_count, fat_count, directory, _, cutoff, mini, mini_count, difat, difat_count = unpack_from("<9I", data, 40)
        per_sector = self.unit // 4
        if (cutoff != 4096 or not 0 < fat_count <= self.count
                or difat_count > (self.count // (per_sector - 1)) + 1 or mini_count > self.count):
            raise _invalid()
        self.used = set()
        fat_ids = _words(data[76:512])
        for _ in range(difat_count):
            block = _words(self._sector(difat))
            fat_ids.extend(block[:-1])
            difat = block[-1]
        if difat not in (END, FREE):
            raise _invalid()
        fat_ids = [sid for sid in fat_ids if sid != FREE]
        if len(fat_ids) != fat_count or fat_count * per_sector < self.count:
            raise _invalid()
        # 항목 번호는 실제 파일 끝까지만 필요하다.
        self.fat = []
        for sid in fat_ids:
            sector = self._sector(sid)
            if len(self.fat) < self.count:
                self.fat.extend(_words(sector))
        if any(self.fat[sid] != 0xFFFFFFFD for sid in fat_ids):
            raise _invalid()
        directory_size = dir_count * self.unit if version == 4 else None
        entries = self._read_chain(directory, directory_size, limit=4 * 1024 * 1024)
        if mini_count * self.unit > (len(data) // 64 + per_sector) * 4:
            raise _invalid()
        self.minifat = _words(self._read_chain(mini, mini_count * self.unit))
        if not entries or entries[66] != 5:
            raise _invalid()
        start, size = unpack_from("<IQ", entries, 116)
        size_mask = 0xFFFFFFFF if version == 3 else 0xFFFFFFFFFFFFFFFF
        self.mini_data = self._read_chain(start, size & size_mask)
        self.mini_used = set()
        self.streams = {}
        pending = [(unpack_from("<I", entries, 76)[0], ())]
        seen = {0}
        paths = set()
        while pending:
            index, parent = pending.pop()
            if index == FREE:
                continue
            if index >= len(entries) // 128 or index in seen or len(parent) > 32:
                raise _invalid()
            seen.add(index)
            offset = index * 128
            length, kind, _, left, right, child = unpack_from("<HBBIII", entries, offset + 64)
            if not 4 <= length <= 64 or length % 2 or kind not in (1, 2):
                raise _invalid()
            try:
                name = entries[offset:offset + length - 2].decode("utf-16le")
            except UnicodeDecodeError:
                raise _invalid() from None
            path = (*parent, name)
            if path in paths or entries[offset + length - 2:offset + length] != b"\0\0":
                raise _invalid()
            paths.add(path)
            pending.extend(((left, parent), (right, parent)))
            if kind == 1:
                pending.append((child, path))
            else:
                if child != FREE:
                    raise _invalid()
                start, size = unpack_from("<IQ", entries, offset + 116)
                self.streams[path] = (start, size & size_mask)

    def _sector(self, sid):
        if sid >= self.count or sid in self.used:
            raise _invalid()
        self.used.add(sid)
        return self.data[sid * self.unit:(sid + 1) * self.unit]

    def _read_chain(self, start, size, *, small=False, limit=None):
        unit = 64 if small else self.unit
        table = self.minifat if small else self.fat
        bound = len(self.mini_data) if small else len(self.data)
        maximum = min(bound, limit) if limit is not None else bound
        if size is not None and size > maximum:
            raise _invalid()
        output = bytearray()
        sid = start
        while sid != END:
            if sid >= len(table) or len(output) >= (maximum if size is None else size):
                raise _invalid()
            if small:
                if sid in self.mini_used or (sid + 1) * unit > bound:
                    raise _invalid()
                self.mini_used.add(sid)
                output.extend(self.mini_data[sid * unit:(sid + 1) * unit])
            else:
                output.extend(self._sector(sid))
            sid = table[sid]
        if size is not None:
            if len(output) < size:
                raise _invalid()
            del output[size:]
        return output

    def read(self, *path):
        entry = self.streams.get(path)
        if entry is None:
            raise ValueError(f"손상된 HWP 문서입니다. {'/'.join(path)} 스트림이 없습니다.")
        start, size = entry
        return self._read_chain(start, size, small=size < 4096)
