"""3.6.7 T3 random checkpoints: match uploaded samples, never assume hits.

Static reference: SportRunMapActivity.G1/M1/m2/S1 and TouchCardBean.
Other point-task modes are rejected until their semantics are verified.
"""
import math
import random

from .coordinates import wgs84_to_gcj02
from .track import haversine

TASK_FIELDS = ('id', 'raType', 'points', 'cardRange', 'raDislikes', 'raMinDislikes', 'raIsOrderSign')


def parse_points(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('任务缺少打卡点坐标，停止开跑')
    result, seen = [], set()
    for item in value.split('|'):
        try:
            lng, lat = map(float, item.split(','))
        except (ValueError, TypeError):
            raise ValueError('任务打卡点坐标格式无效') from None
        if not all(math.isfinite(n) for n in (lng, lat)) or not -180 <= lng <= 180 or not -85 <= lat <= 85:
            raise ValueError('任务打卡点坐标超出范围')
        if (lng, lat) in seen:
            raise ValueError('任务包含重复打卡点，停止开跑')
        seen.add((lng, lat))
        result.append((item, lng, lat))
    if len(result) > 500:
        raise ValueError('任务打卡点过多，停止开跑')
    return result


class CheckpointTracker:
    def __init__(self, task, choose=random.sample):
        self.points, self.marked, self.hits = [], {}, []
        self.radius = 0
        if not task:
            return
        if task.get('raType') != 'T3' or task.get('raIsOrderSign') == 'Y':
            if task.get('points'):
                raise ValueError('当前点位任务模式尚未适配，请使用官方应用；未创建跑步记录')
            return
        points = parse_points(task.get('points'))
        try:
            self.radius = float(task.get('cardRange'))
            count = int(task.get('raDislikes') or 1)
            minimum = int(task.get('raMinDislikes') or 0)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('任务打卡点半径或数量无效') from None
        if not math.isfinite(self.radius) or self.radius <= 0 or count < 1 or minimum < 0:
            raise ValueError('任务打卡点半径或数量无效')
        count = min(len(points), count)
        if count < minimum:
            raise ValueError('任务可选打卡点少于任务要求，停止开跑')
        # Official G1 selects distinct random candidates; keep the same selection
        # for preflight and the entire run, including upload chunk boundaries.
        self.points = points if count == len(points) else choose(points, count)

    def update(self, samples):
        for sample in samples:
            lng, lat = wgs84_to_gcj02(*map(float, sample['point'].split(',')))
            for raw, x, y in self.points:
                if raw not in self.marked and haversine(lat, lng, y, x) < self.radius:
                    self.marked[raw] = len(self.hits)
                    self.hits.append(raw)

    def report(self):
        return [{'point': raw, 'marked': 'Y' if raw in self.marked else 'N',
                 'index': str(self.marked.get(raw, i))} for i, (raw, _, _) in enumerate(self.points)]

    def reset(self):
        self.marked.clear()
        self.hits.clear()

    def require_coverage(self):
        # Conservative local preflight: all selected points must be reachable.
        # This does not claim to reproduce the server's final review policy.
        if len(self.hits) < len(self.points):
            raise ValueError('路线预检仅经过本次所选打卡点 %d/%d（半径 %g 米），请对照地图调整路线；未创建跑步记录' %
                             (len(self.hits), len(self.points), self.radius))
