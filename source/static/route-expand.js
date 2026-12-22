'use strict';

// WGS84 Polygon buffer; never buffer the LineString into a two-sided corridor.
window.BumoExpandRoute = (coordinates, metres, distance) => {
  if (!Number.isFinite(metres) || metres < 1 || metres > 30) throw new Error('外扩距离须在 1～30 米之间');
  if (!window.BumoRouteBuffer) throw new Error('外扩组件未加载，请刷新或重新安装完整版本');
  const polygon = window.BumoRouteBuffer({type: 'Feature', properties: {},
    geometry: {type: 'Polygon', coordinates: [coordinates]}}, metres, {units: 'meters', steps: 8});
  const geometry = polygon && polygon.geometry;
  if (!geometry || geometry.type !== 'Polygon' || geometry.coordinates.length !== 1) {
    throw new Error('外扩结果不是单一无孔闭合路线，请调整原路线或减小距离');
  }
  const raw = geometry.coordinates[0];
  if (!Array.isArray(raw) || raw.length < 4 || raw.some(p => !Array.isArray(p) || p.length !== 2 ||
      !p.every(Number.isFinite) || Math.abs(p[0]) > 180 || Math.abs(p[1]) > 85)) {
    throw new Error('外扩结果坐标无效，请调整原路线');
  }
  // Match the existing route validator's 0.2 m adjacent-node tolerance.
  let ring = [];
  for (const point of raw.slice(0, -1)) {
    if (!ring.length || distance(ring[ring.length-1], point) >= .2) ring.push(point.slice());
  }
  while (ring.length > 1 && distance(ring[0], ring[ring.length-1]) < .2) ring.pop();
  if (ring.length < 3 || ring.length > 500) throw new Error('外扩后节点须为 3～500 个，请减少原路线节点或调整距离');
  const area = points => {
    const [x, y] = points[0];
    return points.reduce((sum, a, i) => {
      const b = points[(i+1) % points.length];
      return sum + (a[0]-x)*(b[1]-y) - (b[0]-x)*(a[1]-y);
    }, 0);
  };
  const originalArea = area(coordinates.slice(0, -1)), nextArea = area(ring);
  if (!originalArea || !nextArea) throw new Error('路线退化，无法外扩');
  if (Math.sign(originalArea) !== Math.sign(nextArea)) ring.reverse();
  let first = 0;
  ring.forEach((point, index) => {
    if (distance(coordinates[0], point) < distance(coordinates[0], ring[first])) first = index;
  });
  ring = ring.slice(first).concat(ring.slice(0, first));
  ring.push(ring[0].slice());
  return ring;
};
