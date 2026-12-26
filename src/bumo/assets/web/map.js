'use strict';

(() => {
  const $ = (id) => document.getElementById(id);
  const ui = window.BumoUI;
  let context, map, tiles, shape, startMarker, runner, animation, preview;
  let coordinates = [], closed = false, drawing = false, editMode = '', saved = false;
  let history = [], arrows = [], drawDots = [], closingGuide = null;
  let dirty = false, step = 0;
  let libraryItems = [];
  let checkpointMarkers, checkpointRanges;
  let searchMarker = null, locateControl = null;
  let expansion = null, expansionLayer = null, expansionBusy = false;
  const pendingActions = new Set();

  async function api(path, method = 'GET', body) {
    const response = await fetch(path, {
      method,
      headers: {'Content-Type': 'application/json'},
      body: body === undefined ? undefined : JSON.stringify(body)
    });
    const data = await response.json();
    if (!response.ok || data.ok === false) throw new Error(data.error || '操作未完成，请重试');
    return data;
  }

  function notice(text, error = false) {
    $('mapNotice').textContent = text;
    $('mapNotice').classList.toggle('error', error);
  }

  function guard(action) {
    return async (event) => {
      const control = event && event.currentTarget;
      if (pendingActions.has(control || action)) return;
      pendingActions.add(control || action);
      const disabled = control && control.disabled;
      if (control && control.tagName === 'BUTTON') control.disabled = true;
      try { await action(); } catch (error) { notice(error.message, true); ui.toast(error.message); }
      finally {
        pendingActions.delete(control || action);
        if (control && control.tagName === 'BUTTON') control.disabled = disabled;
        if (map) updateMetrics();
      }
    };
  }

  function resizeMap() { if (map) requestAnimationFrame(() => map.invalidateSize({pan: false})); }

  function fitRoute() {
    requestAnimationFrame(() => {
      map.invalidateSize({pan: false});
      if (closed && shape) map.fitBounds(shape.getBounds(), {padding: [42, 42], maxZoom: 19, animate: false});
    });
  }

  function collapseSheet(collapsed) {
    $('routeSheet').classList.toggle('collapsed', collapsed);
    $('toggleSheet').textContent = collapsed ? '⌃' : '⌄';
    $('toggleSheet').setAttribute('aria-expanded', String(!collapsed));
    $('toggleSheet').setAttribute('aria-label', collapsed ? '展开路线面板' : '收起路线面板');
    resizeMap();
  }

  function computeLengthMeters() {
    if (!map || coordinates.length < 2) return 0;
    let metres = 0;
    for (let i = 1; i < coordinates.length; i++) {
      metres += map.distance([coordinates[i-1][1], coordinates[i-1][0]], [coordinates[i][1], coordinates[i][0]]);
    }
    return metres;
  }

  function suggestRouteName() {
    if ($('routeName').value.trim()) return;
    const campus = $('campusName').value.trim() || (context && context.school_name) || '校园操场';
    const metres = computeLengthMeters();
    const shortCampus = campus.split(/[,，]/)[0].slice(0, 26);
    $('routeName').value = metres >= 5 ? `${shortCampus} · ${Math.round(metres)}m` : shortCampus;
  }

  function syncCampusConfirmUI() {
    const campus = $('campusName').value.trim();
    const confirmed = $('campusConfirmed').checked;
    $('saveCampusConfirm').checked = confirmed;
    $('saveInlineCampus').hidden = Boolean(campus);
    if (!campus && $('saveCampusInput').value.trim() !== campus) {
      $('saveCampusInput').value = campus;
    }
  }

  function setStep(next) {
    if (expansion && next !== 1) return;
    step = next;
    ['stepPlace', 'stepDraw', 'stepPreview'].forEach((id, index) => { $(id).hidden = index !== step; });
    document.querySelectorAll('[data-step]').forEach(button => {
      const active = Number(button.dataset.step) === step;
      button.classList.toggle('active', active);
      button.setAttribute('aria-selected', String(active));
      button.tabIndex = active ? 0 : -1;
    });
    if (step === 2) {
      if (closed) suggestRouteName();
      syncCampusConfirmUI();
    }
    $('sheetBody').scrollTop = 0;
    collapseSheet(false);
  }

  function focusMap() {
    if (window.matchMedia('(max-width:760px)').matches) collapseSheet(true);
  }

  function stopPlayback() {
    if (animation) cancelAnimationFrame(animation);
    animation = null;
    if (runner) runner.remove();
    runner = null;
    $('playRoute').textContent = '播放 30×';
  }

  function changed() {
    dirty = true;
    stopPlayback();
    preview = null;
    $('playRoute').disabled = true;
    $('previewStats').textContent = '闭合路线后计算圈数和预计用时。';
    $('saveState').textContent = '有未保存修改，请确认位置后点击「保存并使用」。';
    $('saveState').classList.remove('flower-success');
    updateMetrics();
  }

  async function invalidate() {
    if (saved) {
      await api('/api/map/route', 'PUT', {route: null});
      saved = false;
      dirty = true;
      $('saveState').textContent = '路线已解除确认，编辑后需要重新保存。';
    }
  }

  function snapshot() {
    history.push({coordinates: coordinates.map(p => p.slice()), closed});
    if (history.length > 40) history.shift();
  }

  function closeCurrentLoop() {
    if (!drawing || coordinates.length < 3) {
      throw new Error('至少放置三个节点后才能闭合');
    }
    snapshot();
    coordinates.push(coordinates[0].slice());
    closed = true;
    drawing = false;
    editMode = '';
    if (!$('campusName').value.trim() && context && context.school_name) {
      $('campusName').value = context.school_name + '操场';
    }
    suggestRouteName();
    render();
    changed();
    setStep(2);
    fitRoute();
    notice('路线已闭合！核对名称后即可一键「保存并使用」。');
  }

  function updateMetrics() {
    const metres = computeLengthMeters();
    const nodeCount = Math.max(0, coordinates.length - (closed ? 1 : 0));
    $('lapLength').textContent = coordinates.length > 1 ? `${metres.toFixed(1)} 米${closed ? '' : '（未闭合）'}` : '—';
    $('lapReference').textContent = closed && (metres > 800 || metres < 250)
      ? '当前单圈与 400～500 米操场参考范围差距较大，请核对是否画到了整个校区或半圈。'
      : '按实际跑道描点，可用地图比例尺核对 400～500 米的单圈范围。';
    $('nodeCount').textContent = `${nodeCount} 个节点`;

    $('closeLoopBtn').disabled = !(drawing && coordinates.length >= 3);
    $('editRoute').disabled = !closed;
    $('deleteVertex').disabled = !closed;
    $('reverseRoute').disabled = !closed;
    $('previewRoute').disabled = !closed;
    const canSave = closed && $('campusConfirmed').checked && Boolean($('campusName').value.trim());
    $('saveRoute').disabled = !canSave;
    if (closed && !canSave && !saved) {
      const missing = !$('campusName').value.trim() ? '请先填写校区或操场名称' : '请勾选下方确认框后再保存';
      $('saveState').textContent = missing;
    }

    $('drawRoute').classList.toggle('is-active', drawing);
    $('editRoute').classList.toggle('is-active', editMode === 'drag');
    $('deleteVertex').classList.toggle('is-active', editMode === 'delete');

    // Floating drawing / editing HUD on map
    const hudActive = drawing || Boolean(editMode);
    $('drawHud').hidden = !hudActive;
    if (hudActive) {
      $('drawHudStats').textContent = drawing
        ? `${nodeCount} 点 · ${metres.toFixed(1)}m`
        : (editMode === 'drag' ? `拖动节点 · ${metres.toFixed(1)}m` : `点选删点 · ${nodeCount} 点`);
      $('hudUndo').disabled = !history.length;
      $('hudClose').hidden = !drawing;
      $('hudClose').disabled = coordinates.length < 3;
      $('hudDone').hidden = drawing;
    }

    const locked = Boolean(expansion) || expansionBusy;
    for (const id of ['drawRoute', 'closeLoopBtn', 'editRoute', 'deleteVertex', 'reverseRoute', 'undoRoute', 'clearRoute',
      'previewRoute', 'saveRoute', 'campusName', 'campusConfirmed', 'saveCampusConfirm', 'stepTab0', 'stepTab2', 'distanceKm', 'paceSeconds']) {
      if (locked) $(id).disabled = true;
      else if (!['closeLoopBtn', 'editRoute', 'deleteVertex', 'reverseRoute', 'previewRoute', 'saveRoute'].includes(id)) $(id).disabled = false;
    }
    $('playRoute').disabled = locked || !preview;
    document.querySelectorAll('[data-next-step]').forEach(button => { button.disabled = locked; });
    $('expandMetres').disabled = !closed || expansionBusy;
    $('previewExpansion').disabled = !closed || expansionBusy;
    $('applyExpansion').hidden = $('cancelExpansion').hidden = !expansion;
    $('applyExpansion').disabled = expansionBusy || !expansion || !expansion.candidate;
    $('cancelExpansion').disabled = expansionBusy;
    syncCampusConfirmUI();
  }

  function render() {
    if (checkpointMarkers) checkpointMarkers.eachLayer(marker => marker.setZIndexOffset(drawing ? 0 : 1100));
    if (shape) shape.remove();
    if (startMarker) startMarker.remove();
    if (closingGuide) closingGuide.remove();
    arrows.forEach(arrow => arrow.remove()); arrows = [];
    drawDots.forEach(dot => dot.remove()); drawDots = [];
    shape = null; startMarker = null; closingGuide = null;

    const latlngs = coordinates.map(p => [p[1], p[0]]);
    if (latlngs.length) {
      shape = (closed
        ? L.polygon(latlngs.slice(0, -1), {
            fill: true,
            fillColor: '#2547a8',
            fillOpacity: expansion && expansion.candidate ? 0.03 : 0.08,
            color: expansion && expansion.candidate ? '#6d7891' : '#2547a8',
            weight: 4,
            dashArray: expansion && expansion.candidate ? '6 6' : null
          })
        : L.polyline(latlngs, {color: '#2547a8', weight: 4})
      ).addTo(map);

      if (!closed && latlngs.length >= 3) {
        closingGuide = L.polyline([latlngs[latlngs.length - 1], latlngs[0]], {
          color: '#b8944c', weight: 2.5, dashArray: '6 6', interactive: false, pmIgnore: true
        }).addTo(map);
      }

      if (drawing) {
        for (let i = 1; i < latlngs.length; i++) {
          drawDots.push(L.marker(latlngs[i], {
            interactive: false, pmIgnore: true, zIndexOffset: 850,
            icon: L.divIcon({className: '', html: '<div class="vertex-dot"></div>', iconSize: [12, 12], iconAnchor: [6, 6]})
          }).addTo(map));
        }
      }

      shape.on('pm:edit', () => {
        const next = shape.getLatLngs()[0].map(p => [p.lng, p.lat]);
        next.push(next[0].slice());
        if (JSON.stringify(next) !== JSON.stringify(coordinates)) {
          snapshot(); coordinates = next; startMarker.setLatLng([next[0][1], next[0][0]]); changed(); drawArrows();
        }
      });

      startMarker = L.marker(latlngs[0], {
        interactive: drawing, bubblingMouseEvents: false, zIndexOffset: 950,
        icon: L.divIcon({className: '', html: '<div class="start-label">起</div>', iconSize: [32, 32], iconAnchor: [16, 16]})
      }).addTo(map);
      startMarker.bindTooltip(closed ? '起点 · 按箭头方向跑圈' : '起点 · 点击这里或下方「闭合」完成闭合');
      startMarker.on('click', guard(async () => {
        if (!drawing) return;
        closeCurrentLoop();
      }));

      if (closed && editMode) {
        shape.pm.enable({
          allowSelfIntersection: false, snappable: false,
          removeVertexOn: editMode === 'delete' ? 'click' : 'contextmenu',
          removeLayerBelowMinVertexCount: false
        });
      }
      drawArrows();
    }
    updateMetrics();
  }

  function drawArrows() {
    arrows.forEach(arrow => arrow.remove()); arrows = [];
    if (!closed || expansion) return;
    const stride = Math.max(1, Math.ceil((coordinates.length - 1) / 10));
    for (let i = 0; i < coordinates.length - 1; i += stride) {
      const a = coordinates[i], b = coordinates[i+1];
      const pa = map.latLngToLayerPoint([a[1], a[0]]), pb = map.latLngToLayerPoint([b[1], b[0]]);
      if (pa.distanceTo(pb) < 24) continue;
      const angle = Math.atan2(pb.y - pa.y, pb.x - pa.x) * 180 / Math.PI;
      arrows.push(L.marker([(a[1] + b[1]) / 2, (a[0] + b[0]) / 2], {
        interactive: false, pmIgnore: true,
        icon: L.divIcon({className: '', html: `<span class="direction-arrow" style="transform:rotate(${angle}deg)">➤</span>`, iconSize: [20, 20], iconAnchor: [10, 10]})
      }).addTo(map));
    }
  }

  function feature(confirmed = false, routeCoordinates = coordinates) {
    if (!closed) throw new Error('请先闭合路线');
    return {
      type: 'Feature',
      geometry: {type: 'LineString', coordinates: routeCoordinates},
      properties: {
        school_id: context.school_id,
        school_name: context.school_name,
        campus: $('campusName').value.trim(),
        crs: 'WGS84',
        confirmed
      }
    };
  }

  function clearExpansion() {
    if (expansionLayer) expansionLayer.remove();
    expansionLayer = null; expansion = null;
    $('expansionStats').textContent = '原路线灰色虚线，外扩路线蓝色实线。预览不会修改已保存路线。';
  }

  async function previewExpansion() {
    if (!closed || expansionBusy) return;
    if (pendingActions.size > 1) throw new Error('请等待当前操作完成后再预览外扩');
    if (typeof window.BumoExpandRoute !== 'function' || !window.BumoRouteBuffer) throw new Error('外扩组件未加载，请刷新或重新安装完整版本');
    const metres = Number($('expandMetres').value);
    if (!Number.isFinite(metres) || metres < 1 || metres > 30) throw new Error('外扩距离须在 1～30 米之间');
    if (!expansion) expansion = {base: coordinates.map(p => p.slice()), candidate: null};
    expansionBusy = true; drawing = false; editMode = ''; stopPlayback();
    expansion.candidate = null;
    if (expansionLayer) expansionLayer.remove();
    expansionLayer = null; render();
    $('expansionStats').textContent = '正在计算并校验外扩路线…';
    const request = route => api('/api/map/preview', 'POST', {
      route: feature(false, route),
      distance_km: Number($('distanceKm').value),
      pace_sec_per_km: Number($('paceSeconds').value)
    });
    try {
      const before = await request(expansion.base);
      const candidate = window.BumoExpandRoute(expansion.base, metres, (a, b) => map.distance([a[1], a[0]], [b[1], b[0]]));
      const after = await request(candidate);
      expansion.candidate = candidate;
      expansionLayer = L.polyline(candidate.map(p => [p[1], p[0]]), {color: '#2547a8', weight: 4, interactive: false, pmIgnore: true}).addTo(map);
      render(); expansionLayer.bringToFront();
      map.fitBounds(expansionLayer.getBounds().extend(shape.getBounds()), {padding: [42, 42], maxZoom: 19, animate: false});
      $('expansionStats').textContent = `外扩 ${metres} 米：单圈 ${before.lap_m.toFixed(1)} → ${after.lap_m.toFixed(1)} 米。\n请核对实际跑道，再应用并保存；外扩不保证官方踩点合格。`;
      notice('外扩预览已生成，原路线尚未改变。');
    } catch (error) {
      $('expansionStats').textContent = error.message + '；可修改距离重试或取消。';
      throw error;
    } finally { expansionBusy = false; updateMetrics(); }
  }

  async function applyExpansion() {
    if (!expansion || !expansion.candidate || expansionBusy) return;
    expansionBusy = true; updateMetrics();
    try {
      await invalidate();
      snapshot(); coordinates = expansion.candidate.map(p => p.slice()); closed = true;
      clearExpansion(); render(); changed();
      notice('外扩已应用，尚未保存。可调整节点或直接进入「预览保存」。');
    } finally { expansionBusy = false; updateMetrics(); }
  }

  async function calculate() {
    const data = await api('/api/map/preview', 'POST', {
      route: feature(),
      distance_km: Number($('distanceKm').value),
      pace_sec_per_km: Number($('paceSeconds').value)
    });
    stopPlayback(); preview = data;
    $('previewStats').textContent = `${data.full_laps} 个完整圈 + ${data.remainder_m.toFixed(1)} 米\n总计 ${(data.distance_m / 1000).toFixed(2)} 公里，约 ${(data.duration_s / 60).toFixed(1)} 分钟`;
    $('playRoute').disabled = false;
    fitRoute();
    notice('预览已计算。播放只演示路线，不会创建跑步记录。');
  }

  function play() {
    if (animation) { stopPlayback(); return; }
    if (!preview) return;
    const data = preview, begin = performance.now(); let index = 0;
    runner = L.marker([data.coordinates[0][1], data.coordinates[0][0]], {
      interactive: false, pmIgnore: true, zIndexOffset: 1200,
      icon: L.divIcon({className: '', html: '<div class="runner-dot"></div>', iconSize: [16, 16], iconAnchor: [8, 8]})
    }).addTo(map);
    $('playRoute').textContent = '停止播放';
    const tick = (now) => {
      const elapsed = (now - begin) * 30;
      while (index < data.elapsed_ms.length - 2 && data.elapsed_ms[index+1] < elapsed) index++;
      const next = Math.min(index + 1, data.coordinates.length - 1), a = data.coordinates[index], b = data.coordinates[next];
      const ratio = Math.min(1, (elapsed - data.elapsed_ms[index]) / Math.max(1, data.elapsed_ms[next] - data.elapsed_ms[index]));
      runner.setLatLng([a[1] + (b[1] - a[1]) * ratio, a[0] + (b[0] - a[0]) * ratio]);
      if (elapsed >= data.duration_s * 1000) { animation = null; $('playRoute').textContent = '播放 30×'; notice('预览播放完成。'); return; }
      animation = requestAnimationFrame(tick);
    };
    animation = requestAnimationFrame(tick);
  }

  function selectedLibraryItem() {
    const selected = document.querySelector('input[name="savedRoute"]:checked')?.value;
    return libraryItems.find(item => item.id === selected) || null;
  }

  async function refreshLibrary() {
    const selected = document.querySelector('input[name="savedRoute"]:checked')?.value;
    const data = await api('/api/map/library');
    libraryItems = data.routes || [];
    $('routeLibrary').replaceChildren();
    const next = libraryItems.find(item => item.id === selected) || libraryItems.find(item => item.active) || libraryItems[0];
    for (const item of libraryItems) {
      const label = document.createElement('label');
      label.className = 'library-item' + (item.active ? ' current' : '');
      const radio = document.createElement('input');
      radio.type = 'radio'; radio.name = 'savedRoute'; radio.value = item.id; radio.checked = item === next;
      const copy = document.createElement('span'), name = document.createElement('strong'), detail = document.createElement('span');
      name.textContent = item.name + (item.active ? ' · 当前路线' : '');
      detail.textContent = item.route.properties.campus + ' · 单圈 ' + item.route.properties.lap_m.toFixed(1) + ' 米';
      copy.append(name, detail); label.append(radio, copy);
      $('routeLibrary').append(label);
    }
    const empty = !libraryItems.length;
    $('loadLibraryRoute').disabled = empty;
    $('renameLibraryRoute').disabled = empty;
    $('deleteLibraryRoute').disabled = empty;
    $('libraryState').textContent = libraryItems.length ? `当前学校已保存 ${libraryItems.length} 条路线。` : '当前学校还没有保存路线，画一圈后保存即可。';
  }

  function showCheckpoint(point) {
    const box = document.createElement('div'); box.className = 'checkpoint-popup';
    const reference = (point.source || context.checkpoint_source) === 'reference';
    const heading = document.createElement('strong'); heading.textContent = (reference ? '参考点 ' : '打卡点 ') + Number(point.index);
    const detail = document.createElement('p'); detail.textContent = (reference ? '参考半径：' : '服务端有效半径：') + Number(point.radius_m) + (reference ? ' 米（非实时任务）' : ' 米');
    const tip = document.createElement('p'); tip.textContent = reference ? '历史范围仅供绘图，不代表当前任务要求；以最新任务为准。' : '以最新任务为准；显示与定位不会修改打卡规则。';
    const locate = document.createElement('button'); locate.className = 'ui-button'; locate.textContent = '定位到此点';
    locate.onclick = () => {
      focusMap();
      requestAnimationFrame(() => { map.invalidateSize({pan: false}); map.setView([point.lat, point.lng], Math.max(19, map.getZoom()), {animate: false}); });
    };
    box.append(heading, detail, tip, locate);
    $('checkpointDetail').textContent = (reference ? '离线参考点 ' : '打卡点 ') + Number(point.index) + ' · ' + (reference ? '参考半径 ' : '有效半径 ') + Number(point.radius_m) + ' 米';
    focusMap();
    requestAnimationFrame(() => {
      map.invalidateSize({pan: false}); map.panTo([point.lat, point.lng], {animate: false});
      L.popup({maxWidth: 260, closeButton: true, autoPan: false}).setLatLng([point.lat, point.lng]).setContent(box).openOn(map);
    });
  }

  // ---- Floating Map Search & Locate ----
  function closeSearchResults() {
    $('mapSearchResults').hidden = true;
  }

  function focusSearchPlace(place) {
    closeSearchResults();
    focusMap();
    const bbox = place.bbox;
    if (Array.isArray(bbox) && bbox.length === 4) {
      const bounds = [[bbox[0], bbox[2]], [bbox[1], bbox[3]]];
      map.fitBounds(bounds, {padding: [40, 40], maxZoom: 18, animate: true});
    } else {
      map.setView([place.lat, place.lng], 17, {animate: true});
    }
    if (searchMarker) searchMarker.remove();
    searchMarker = L.marker([place.lat, place.lng], {
      pmIgnore: true, zIndexOffset: 1050,
      icon: L.divIcon({className: '', html: '<div class="search-pin"></div>', iconSize: [28, 28], iconAnchor: [14, 28]})
    }).addTo(map);

    const shortName = String(place.name || '').split(/[,，]/)[0].trim().slice(0, 60) || '目标操场';
    const popupBox = document.createElement('div');
    popupBox.className = 'search-popup';
    const title = document.createElement('strong'); title.textContent = shortName;
    const coords = document.createElement('p'); coords.textContent = `${Number(place.lat).toFixed(5)}, ${Number(place.lng).toFixed(5)}`;
    const useBtn = document.createElement('button'); useBtn.type = 'button'; useBtn.className = 'ui-button primary'; useBtn.textContent = '设为当前校区并去画路线';
    useBtn.onclick = () => {
      $('campusName').value = shortName;
      $('campusConfirmed').checked = true;
      $('saveCampusConfirm').checked = true;
      if (!$('routeName').value.trim()) $('routeName').value = shortName;
      updateMetrics();
      setStep(1);
      map.closePopup();
      notice(`已设为「${shortName}」，点击「画路线」即可开始描点。`);
    };
    popupBox.append(title, coords, useBtn);
    searchMarker.bindPopup(popupBox, {
      maxWidth: 260,
      autoPanPaddingTopLeft: L.point(16, 144),
      autoPanPaddingBottomRight: L.point(16, 48)
    }).openPopup();
    notice(`已定位到：${shortName}`);
  }

  async function runMapSearch() {
    const query = $('mapSearchInput').value.trim();
    if (query.length < 2) {
      notice('请输入至少 2 个字的学校/操场名，或输入经纬度坐标', true);
      return;
    }
    const box = $('mapSearchResults');
    box.hidden = false;
    box.innerHTML = '<div class="place-result"><span>正在检索地点…</span></div>';
    try {
      const data = await api('/api/map/search?q=' + encodeURIComponent(query));
      const results = data.results || [];
      box.replaceChildren();
      if (!results.length) {
        box.innerHTML = '<div class="place-result"><span>未找到匹配地点，请换个关键词或直接输入经纬度（如 31.774, 117.201）。</span></div>';
        return;
      }
      const sourceLabels = {coordinate: '坐标直达', arcgis: '精准检索', nominatim: 'OSM 检索'};
      for (const item of results) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'place-result';
        btn.setAttribute('role', 'option');
        const title = document.createElement('strong'); title.textContent = item.name;
        const meta = document.createElement('span');
        meta.textContent = `${Number(item.lat).toFixed(5)}, ${Number(item.lng).toFixed(5)} · ${sourceLabels[item.source] || '地图定位'}`;
        btn.append(title, meta);
        btn.onclick = () => focusSearchPlace(item);
        box.append(btn);
      }
      if (results.length === 1 && results[0].source === 'coordinate') {
        focusSearchPlace(results[0]);
      }
    } catch (error) {
      box.replaceChildren();
      const errRow = document.createElement('div'); errRow.className = 'place-result';
      errRow.innerHTML = `<span class="error-text">${error.message}</span>`;
      box.append(errRow);
      notice(error.message, true);
    }
  }

  async function init() {
    context = await api('/api/map/context');
    $('mapVersion').textContent = 'v' + context.version;
    $('schoolLabel').textContent = context.school_name ? ('当前学校：' + context.school_name) : '请先在设置页填写学校名称';
    $('distanceKm').value = context.distance_km; $('paceSeconds').value = context.pace_sec_per_km;
    ui.mount('route', context.map_only);
    await ui.ensureDisclaimer(context.map_only);
    if (context.map_only) { $('panelLink').removeAttribute('href'); $('panelLink').textContent = '学校信息请回桌面设置'; }
    else $('panelLink').addEventListener('click', event => { event.preventDefault(); ui.navigate('/panel'); });

    ui.setNavigationGuard(async () => {
      if (expansionBusy) { notice('正在处理外扩，请稍候再离开。'); return false; }
      if ((!dirty && !expansion) || !coordinates.length) return true;
      const leave = await ui.confirm(expansion ? '外扩预览尚未应用。离开后预览及未保存修改将丢失，确定离开？' : '路线有未保存的修改。离开后，这些修改将丢失；请先保存路线。');
      if (leave) { clearExpansion(); dirty = false; }
      return leave;
    });
    window.addEventListener('beforeunload', event => { if ((dirty || expansion) && coordinates.length) { event.preventDefault(); event.returnValue = ''; } });

    document.querySelectorAll('[data-step]').forEach(button => {
      button.addEventListener('click', () => setStep(Number(button.dataset.step)));
      button.addEventListener('keydown', event => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
        event.preventDefault();
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? 2 : (step + (event.key === 'ArrowRight' ? 1 : 2)) % 3;
        setStep(next); $('stepTab' + next).focus();
      });
    });
    document.querySelectorAll('[data-next-step]').forEach(button => button.addEventListener('click', () => setStep(Number(button.dataset.nextStep))));
    $('toggleSheet').addEventListener('click', () => collapseSheet(!$('routeSheet').classList.contains('collapsed')));

    // Search bar events
    $('mapSearchForm').addEventListener('submit', event => { event.preventDefault(); runMapSearch(); });
    $('mapSearchInput').addEventListener('input', () => {
      const hasVal = Boolean($('mapSearchInput').value.trim());
      $('mapSearchClear').hidden = !hasVal;
      if (!hasVal) closeSearchResults();
    });
    $('mapSearchClear').addEventListener('click', () => {
      $('mapSearchInput').value = '';
      $('mapSearchClear').hidden = true;
      closeSearchResults();
      if (searchMarker) { searchMarker.remove(); searchMarker = null; }
    });
    document.addEventListener('click', event => {
      if (!event.target.closest('.map-search-overlay')) closeSearchResults();
    });

    $('previewExpansion').addEventListener('click', guard(previewExpansion));
    $('applyExpansion').addEventListener('click', guard(applyExpansion));
    $('cancelExpansion').addEventListener('click', () => {
      if (expansionBusy) return;
      clearExpansion(); render(); notice('已取消外扩，原路线保持不变。');
    });
    $('expandMetres').addEventListener('input', () => {
      if (!expansion || expansionBusy) return;
      expansion.candidate = null;
      if (expansionLayer) expansionLayer.remove();
      expansionLayer = null; render();
      $('expansionStats').textContent = '距离已修改，请重新预览。每次计算均基于本次预览开始时的原路线。';
    });

    if (!window.L || !L.PM || !L.tileLayer.provider || !L.TileLayer.Fallback || !window.BumoImagery) {
      throw new Error('地图组件未加载，请刷新或重新安装完整版本');
    }
    map = L.map('routeMap', {preferCanvas: true, doubleClickZoom: false, zoomAnimation: false, maxZoom: 22})
      .setView([context.default_place.lat, context.default_place.lng], context.default_place.zoom);
    L.PM.setOptIn(false);
    tiles = window.BumoImagery(map, context);

    // GPS LocateControl (leaflet.locatecontrol@0.91.0)
    if (L.control && typeof L.control.locate === 'function') {
      locateControl = L.control.locate({
        position: 'topright',
        flyTo: true,
        keepCurrentZoomLevel: false,
        initialZoomLevel: 17,
        drawCircle: true,
        showCompass: true,
        setView: 'once',
        locateOptions: {enableHighAccuracy: true, timeout: 12000, maximumAge: 15000},
        strings: {
          title: '定位到当前位置',
          metersUnit: '米',
          popup: '当前定位（精度约 {distance} {unit}）',
          outsideMapBoundsMsg: '当前位置超出地图范围'
        },
        onLocationError: () => {
          notice('未能获取手机定位，请检查定位权限/GPS开关，或直接用顶部搜索栏搜操场。', true);
          ui.toast('定位失败，请检查系统定位权限或使用顶部搜索');
        },
        onLocationOutsideMapBounds: () => notice('当前位置超出地图范围', true)
      }).addTo(map);
    }

    $('checkpointNote').textContent = context.checkpoint_note || '暂无任务打卡点缓存。';
    checkpointMarkers = L.layerGroup().addTo(map);
    checkpointRanges = L.layerGroup().addTo(map);
    const rangeRenderer = L.svg({padding: .5});
    const reference = context.checkpoint_source === 'reference';
    if (reference) $('checkpointDetail').textContent = '点击编号圆圈查看参考范围；这不是当前任务的有效范围。';
    $('rangeSource').textContent = reference ? '离线参考 · 非实时' : '任务缓存范围';
    $('rangeSource').classList.toggle('reference', reference);
    $('rangeSource').hidden = !(context.checkpoints || []).length;

    for (const point of context.checkpoints || []) {
      L.circle([point.lat, point.lng], {
        renderer: rangeRenderer, radius: point.radius_m,
        color: reference ? '#947536' : '#2547a8', weight: 2,
        dashArray: reference ? '6 4' : null,
        className: reference ? 'checkpoint-range-reference' : 'checkpoint-range-task',
        fillColor: reference ? '#b6995c' : '#2547a8', fillOpacity: .16,
        pmIgnore: true, interactive: false
      }).addTo(checkpointRanges);
      const marker = L.marker([point.lat, point.lng], {
        pmIgnore: true, interactive: true, bubblingMouseEvents: false, keyboard: true, zIndexOffset: 1100,
        title: (reference ? '离线参考点 ' : '打卡点 ') + Number(point.index) + '，' + (reference ? '参考半径 ' : '有效半径 ') + Number(point.radius_m) + ' 米',
        icon: L.divIcon({className: '', html: `<span class="checkpoint-label${reference ? ' reference' : ''}">${Number(point.index)}</span>`, iconSize: [44, 44], iconAnchor: [22, 22]})
      }).addTo(checkpointMarkers).on('click', () => showCheckpoint(point));
      const handleKey = event => { if (event.key === 'Enter' || event.key === ' ') { L.DomEvent.stop(event); showCheckpoint(point); } };
      const attachKeys = () => L.DomEvent.on(marker.getElement(), 'keydown', handleKey);
      marker.on('add', attachKeys); attachKeys();
    }

    if (!context.route && checkpointRanges.getLayers().length) {
      const ranges = checkpointRanges.getLayers(), bounds = ranges[0].getBounds();
      ranges.slice(1).forEach(circle => bounds.extend(circle.getBounds()));
      map.fitBounds(bounds, {padding: [30, 30], maxZoom: 18, animate: false});
    }
    for (const [id, layer] of [['showCheckpoints', checkpointMarkers], ['showCheckpointRanges', checkpointRanges]]) {
      $(id).onchange = () => {
        if ($(id).checked) layer.addTo(map); else map.removeLayer(layer);
        $('rangeSource').hidden = !(context.checkpoints || []).length || (!$('showCheckpoints').checked && !$('showCheckpointRanges').checked);
      };
    }

    // Route library controls: use, rename, delete
    $('loadLibraryRoute').onclick = guard(async () => {
      const item = selectedLibraryItem();
      if (!item) throw new Error('请先选择已保存路线');
      if (expansionBusy) throw new Error('请等待外扩计算完成');
      if ((dirty || expansion) && !(await ui.confirm('使用收藏路线会放弃当前未保存的修改和外扩预览，是否继续？'))) return;
      const data = await api('/api/map/library/use', 'POST', {id: item.id});
      clearExpansion(); stopPlayback(); preview = null; history = []; context.route = data.route;
      coordinates = data.route.geometry.coordinates.map(p => p.slice()); closed = saved = true; dirty = drawing = false; editMode = '';
      $('campusName').value = data.route.properties.campus; $('campusConfirmed').checked = true; $('routeName').value = item.name;
      render(); $('saveState').textContent = '已设为当前路线：' + item.name; await refreshLibrary(); fitRoute();
      notice('已切换当前路线，不会自动开始跑步。');
      ui.toast('已切换到路线：' + item.name);
    });

    $('renameLibraryRoute').onclick = guard(async () => {
      const item = selectedLibraryItem();
      if (!item) throw new Error('请先选择要重命名的路线');
      const nextName = window.prompt('输入新的路线名称（1～60字）', item.name);
      if (nextName === null) return;
      await api('/api/map/library/rename', 'POST', {id: item.id, name: nextName});
      if ($('routeName').value === item.name) $('routeName').value = nextName.trim();
      await refreshLibrary();
      ui.toast('路线已重命名');
    });

    $('deleteLibraryRoute').onclick = guard(async () => {
      const item = selectedLibraryItem();
      if (!item) throw new Error('请先选择要删除的路线');
      if (!(await ui.confirm(`确定从收藏中删除「${item.name}」吗？`, {title: '删除收藏路线', confirmText: '删除', cancelText: '取消'}))) return;
      await api('/api/map/library/delete', 'POST', {id: item.id});
      await refreshLibrary();
      ui.toast('已删除收藏路线');
    });

    await refreshLibrary();
    new ResizeObserver(resizeMap).observe(document.querySelector('.map-area'));
    map.on('zoomend', drawArrows);
    map.on('click', (event) => {
      if (!drawing) return;
      const next = [event.latlng.lng, event.latlng.lat];
      if (coordinates.length >= 500) { notice('最多 500 个节点，请闭合或撤销。', true); return; }
      if (coordinates.length && map.distance(event.latlng, [coordinates[coordinates.length - 1][1], coordinates[coordinates.length - 1][0]]) < .2) return;
      snapshot(); coordinates.push(next); render(); changed();
    });

    // Drawing & editing controls
    $('drawRoute').addEventListener('click', guard(async () => {
      await invalidate(); snapshot(); coordinates = []; closed = false; drawing = true; editMode = ''; $('routeName').value = '';
      render(); changed(); notice('沿跑道点击放置节点，放满 3 点后可点下方「闭合」或金色起点。');
      focusMap();
    }));
    $('closeLoopBtn').addEventListener('click', guard(async () => closeCurrentLoop()));
    $('hudClose').addEventListener('click', guard(async () => closeCurrentLoop()));
    $('hudDone').addEventListener('click', () => {
      editMode = ''; render(); notice('节点调整完成，可前往「预览保存」保存路线。');
      collapseSheet(false);
    });

    for (const [id, mode] of [['editRoute', 'drag'], ['deleteVertex', 'delete']]) {
      $(id).addEventListener('click', guard(async () => {
        await invalidate(); drawing = false; editMode = editMode === mode ? '' : mode; render();
        focusMap();
        $('drawHint').textContent = mode === 'delete' && editMode
          ? '点击蓝色编辑节点删除；至少保留三个节点。'
          : '拖动蓝色节点调整路线，完成后点击地图下方「完成」。';
      }));
    }

    $('reverseRoute').addEventListener('click', guard(async () => {
      if (!closed || coordinates.length < 4) return;
      await invalidate();
      snapshot();
      const ring = coordinates.slice(0, -1);
      const reversed = [ring[0]].concat(ring.slice(1).reverse());
      reversed.push(reversed[0].slice());
      coordinates = reversed;
      render(); changed();
      notice('已反转跑圈方向（顺时针 ↔ 逆时针）。');
      ui.toast('跑圈方向已反转');
    }));

    const doUndo = guard(async () => {
      if (!history.length) return;
      await invalidate();
      const previous = history.pop();
      coordinates = previous.coordinates;
      closed = previous.closed;
      drawing = !closed && coordinates.length > 0;
      editMode = '';
      render(); changed();
    });
    $('undoRoute').addEventListener('click', doUndo);
    $('hudUndo').addEventListener('click', doUndo);

    $('clearRoute').addEventListener('click', guard(async () => {
      await invalidate(); snapshot(); coordinates = []; closed = drawing = false; editMode = '';
      $('campusConfirmed').checked = false; render(); changed();
      notice('路线已清空，请重新定位并绘制。');
    }));

    $('campusName').addEventListener('input', () => { $('campusConfirmed').checked = false; changed(); });
    $('campusName').addEventListener('change', guard(async () => { await invalidate(); }));
    $('saveCampusInput').addEventListener('input', () => {
      $('campusName').value = $('saveCampusInput').value;
      updateMetrics();
    });
    const onConfirmToggle = guard(async () => {
      if (!$('campusConfirmed').checked) await invalidate();
      updateMetrics();
    });
    $('campusConfirmed').addEventListener('change', onConfirmToggle);
    $('saveCampusConfirm').addEventListener('change', () => {
      $('campusConfirmed').checked = $('saveCampusConfirm').checked;
      onConfirmToggle();
    });

    for (const id of ['distanceKm', 'paceSeconds']) {
      $(id).addEventListener('input', () => {
        stopPlayback(); preview = null; $('playRoute').disabled = true;
        $('previewStats').textContent = '参数已修改，请重新计算预览。';
      });
    }
    $('previewRoute').addEventListener('click', guard(calculate));
    $('playRoute').addEventListener('click', play);

    $('saveRoute').addEventListener('click', guard(async () => {
      if (!$('campusName').value.trim()) throw new Error('请先填写校区或操场名称');
      if (!$('campusConfirmed').checked) throw new Error('请先勾选确认校区位置');
      suggestRouteName();
      const name = $('routeName').value.trim();
      if (!name) throw new Error('请填写路线名称');
      const data = await api('/api/map/route', 'PUT', {route: feature(true), name});
      await refreshLibrary();
      saved = true; dirty = false; drawing = false; editMode = '';
      coordinates = data.route.geometry.coordinates; render();
      context.route = data.route;
      $('saveState').textContent = '已保存并设为当前路线：' + name;
      $('saveState').classList.add('flower-success');
      notice('路线已保存！现在可以返回首页跑一次或开启定时。');
      ui.toast('路线已保存并生效');
    }));

    if (context.route) {
      coordinates = context.route.geometry.coordinates; closed = saved = true;
      $('campusName').value = context.route.properties.campus; $('campusConfirmed').checked = true;
      const active = libraryItems.find(item => item.active);
      $('routeName').value = active ? active.name : '';
      render(); map.fitBounds(shape.getBounds(), {padding: [50, 50], maxZoom: 18, animate: false});
      $('saveState').textContent = '已恢复这所学校的保存路线。';
      notice('已恢复保存路线。可在顶部搜索新操场，或直接编辑/预览。');
      setStep(2);
    } else {
      render();
    }
    ui.renderIcons();
  }

  init().catch(error => notice(error.message, true));
})();
