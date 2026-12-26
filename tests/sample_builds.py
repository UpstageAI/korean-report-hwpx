"""기관별 예시를 한 번 생성해 같은 원고를 검사하는 시험들이 공유한다."""

from contextlib import contextmanager, ExitStack
from functools import cache, partial
from typing import NamedTuple
from zipfile import ZipFile

import pytest


def agency_cases(agencies):
    """같은 기관의 예시를 읽는 시험은 같은 xdist 작업자에 배정한다."""
    return [pytest.param(org, marks=pytest.mark.xdist_group(f"agency-{org}")) for org in agencies]


class BuiltSample(NamedTuple):
    composer: object
    archive: ZipFile
    section: str
    header: str
    preview: str


@contextmanager
def sample_builds(agencies, compose, document, directory):
    with ExitStack() as archives:
        @cache
        def build(org):
            path = directory / f"{org or '공통'}.hwpx"
            composer = compose(org, document, path)
            archive = archives.enter_context(ZipFile(path))
            return BuiltSample(
                composer, archive, archive.read("Contents/section0.xml").decode(),
                archive.read("Contents/header.xml").decode(), archive.read("Preview/PrvText.txt").decode(),
            )

        yield {org: partial(build, org) for org in agencies}
