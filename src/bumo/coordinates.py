"""WGS84 -> GCJ-02. Port of wandergis/coordtransform (MIT).

Pinned upstream and licence: docs/map-dependencies.json,
vendor/coordtransform-LICENSE.txt. Conversion is applied only at upload.
"""
import math


def gcj02_to_wgs84(lng, lat):
    """Invert the existing transform for displaying server checkpoint circles."""
    x, y = lng, lat
    for _ in range(10):
        transformed = wgs84_to_gcj02(x, y)
        dx, dy = transformed[0]-lng, transformed[1]-lat
        x, y = x-dx, y-dy
        if max(abs(dx), abs(dy)) < 1e-10:
            break
    return x, y


def wgs84_to_gcj02(lng, lat):
    if not (73.66 < lng < 135.05 and 3.86 < lat < 53.55):
        return lng, lat
    x, y = lng - 105.0, lat - 35.0
    dlat = -100 + 2*x + 3*y + .2*y*y + .1*x*y + .2*math.sqrt(abs(x))
    dlat += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi))*2/3
    dlat += (20*math.sin(y*math.pi) + 40*math.sin(y/3*math.pi))*2/3
    dlat += (160*math.sin(y/12*math.pi) + 320*math.sin(y*math.pi/30))*2/3
    dlng = 300 + x + 2*y + .1*x*x + .1*x*y + .1*math.sqrt(abs(x))
    dlng += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi))*2/3
    dlng += (20*math.sin(x*math.pi) + 40*math.sin(x/3*math.pi))*2/3
    dlng += (150*math.sin(x/12*math.pi) + 300*math.sin(x/30*math.pi))*2/3
    rad = lat / 180 * math.pi
    magic = 1 - .00669342162296594323 * math.sin(rad)**2
    dlat = dlat * 180 / ((6378245.0 * (1-.00669342162296594323)) / (magic*math.sqrt(magic)) * math.pi)
    dlng = dlng * 180 / (6378245.0 / math.sqrt(magic) * math.cos(rad) * math.pi)
    return lng + dlng, lat + dlat
