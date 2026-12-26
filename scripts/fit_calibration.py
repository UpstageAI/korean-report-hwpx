"""개발용, 패키지에 들어가지 않음. 실제 줄 시작 위치로 글자 폭 비율을 보정한다."""
import itertools

from korean_report_hwpx.engine.fit import W, wrap


def calibrate(samples, grid=None):
    """폭 후보마다 예측 줄 시작을 실측값과 비교해 최적 비율과 일치율을 돌려준다."""
    grid = grid or {"space": [0.25, 0.3, 0.33, 0.4, 0.5], "digit": [0.5, 0.55, 0.6], "narrow": [0.25, 0.3, 0.35, 0.5]}
    best_count, best_widths = -1, None
    for values in itertools.product(*grid.values()):
        widths = {**W, **dict(zip(grid, values))}
        count = 0
        for text, pt, spacing, ratio, first, rest, starts, keep_word, *_ in samples:
            lines = wrap(text, pt, spacing, first, rest, ratio, widths, keep_word)
            positions = []
            offset = 0
            for line in lines:
                positions.append(offset)
                offset += len(line)
            count += positions == starts
        if count > best_count:
            best_count, best_widths = count, widths
    return best_widths, best_count / max(1, len(samples))
