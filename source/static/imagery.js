/* Provider configuration: leaflet-providers. Parent tiles: TileLayer.Fallback.
 * Local adapter bounds fallback depth/time and reports every visible tile.
 */
'use strict';
window.BumoImagery = function(map, context) {
  const status = document.getElementById('zoomDetail');
  const errorBox = document.getElementById('tileError');
  const errorText = document.getElementById('tileErrorText');
  let active, queued = false;
  const native = Number(context.native_zoom === undefined ? 19 : context.native_zoom), maximum = Number(context.max_zoom || 22);
  const BoundedFallback = L.TileLayer.Fallback.extend({
    createTile(coords, done) {
      const tile = L.TileLayer.Fallback.prototype.createTile.call(this, coords, done);
      tile._bumoFailed = false;
      this._watch(tile, done);
      return tile;
    },
    _watch(tile, done) {
      clearTimeout(tile._bumoTimer);
      tile._bumoTimer = setTimeout(() => {
        if (!tile._bumoCancelled && !tile.complete) this._tileOnError(done, tile, new Error('tile timeout'));
      }, 8000);
    },
    _tileOnLoad(done, tile) {
      clearTimeout(tile._bumoTimer);
      L.TileLayer.prototype._tileOnLoad.apply(this, arguments);
    },
    _tileOnError(done, tile, error) {
      clearTimeout(tile._bumoTimer);
      if ((tile._fallbackScale || 1) >= 4 || tile._originalCoords.z <= 0) {
        tile._bumoFailed = true;
        Object.assign(tile.style, {width:'256px',height:'256px',marginLeft:'0px',marginTop:'0px',clip:'auto'});
        this._originalTileOnError(done, tile, error);
      } else {
        L.TileLayer.Fallback.prototype._tileOnError.call(this, done, tile, error);
        this._watch(tile, done);
      }
    }
  });
  function make(url, provider, label) {
    const configured = provider ? L.tileLayer.provider(provider) : L.tileLayer(url);
    const layer = new BoundedFallback(url, Object.assign({}, configured.options, {
      maxNativeZoom:native, maxZoom:maximum, minNativeZoom:0,
      keepBuffer:2, updateWhenIdle:true, updateWhenZooming:false, errorTileUrl:'/static/tile-error.svg'
    }));
    layer._bumoStates = new Map(); layer._bumoLabel = label;
    layer.on('tileloadstart', event => { layer._bumoStates.set(event.tile, 'loading'); update(); });
    layer.on('tileload', event => { layer._bumoStates.set(event.tile, event.tile._bumoFailed ? 'error' : 'loaded'); update(); });
    layer.on('tileerror', event => { layer._bumoStates.set(event.tile, 'error'); update(); });
    layer.on('tilefallback', () => update());
    layer.on('tileunload', event => {
      clearTimeout(event.tile._bumoTimer); event.tile._bumoCancelled = true;
      layer._bumoStates.delete(event.tile); update();
    });
    return layer;
  }
  function update() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      if (!active) return;
      const box = map.getContainer().getBoundingClientRect();
      const visible = [...active._bumoStates.entries()].filter(([tile]) => {
        const r = tile.getBoundingClientRect();
        return tile.isConnected && r.right>box.left && r.left<box.right && r.bottom>box.top && r.top<box.bottom;
      });
      const failed = visible.filter(([,state]) => state==='error').length;
      const loading = visible.filter(([,state]) => state==='loading').length;
      const fallback = visible.some(([tile]) => tile._fallbackScale > 1 && !tile._bumoFailed);
      const zoom = map.getZoom();
      let text = `${active._bumoLabel} · ${zoom} 级`;
      if (zoom>native) text += `（${native}级底图放大）`;
      if (loading) text += ` · 加载 ${loading} 块`;
      status.textContent = text;
      errorBox.hidden = !failed && !fallback;
      errorText.textContent = failed ? `${failed} 块底图未加载，可重试或切换地图。`
        : '局部高精细影像缺失，已回退到较低层级，避免放大后空白。';
    });
  }
  const imagery = make(context.tile_url, context.imagery_provider, '卫星影像');
  const road = make(context.road_tile_url || context.tile_url, context.road_provider, '道路地图');
  active = imagery;
  imagery.addTo(map);
  L.control.layers({'卫星影像':imagery,'道路地图':road}, null, {collapsed:false,position:'topright'}).addTo(map);
  L.control.scale({imperial:false,maxWidth:110,position:'bottomleft'}).addTo(map);
  map.on('baselayerchange', event => { active = event.layer; update(); });
  map.on('moveend zoomend resize', update);
  document.getElementById('retryTiles').addEventListener('click', () => { active.redraw(); update(); });
  update();
  return {imagery, road};
};
