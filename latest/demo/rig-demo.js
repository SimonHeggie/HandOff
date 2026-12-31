/* Plays the manual's 2D Rig demo: the rig beside the three rendered frames it was built from, looping.
   The rig is drawn by Rigby2D's own runtime (demo/rigby2d-runtime.js, MIT OR Apache-2.0). */
(function () {
  'use strict';
  var root = document.getElementById('rigdemo'); if (!root) return;
  var FPS = 30, LAST = 15, W = 540, H = 960;
  var $ = function (id) { return document.getElementById(id); };
  var pics = Array.prototype.slice.call(root.querySelectorAll('.rd-pic')), rigCanvas = $('rd-rig'), wireCanvas = $('rd-wire-canvas'), msg = $('rd-msg');
  var frame = 0, playing = true, last = 0, rig = null, started = false, edges = [], drawn = '', nudge = {}, targets = [], drag = null, moved = 0;

  function script(src) { return new Promise(function (ok, bad) { var s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = function () { bad(new Error('could not load ' + src)); }; document.head.appendChild(s); }); }
  function image(src) { return new Promise(function (ok, bad) { var i = new Image(); i.onload = function () { ok(i); }; i.onerror = function () { bad(new Error('could not load a picture')); }; i.src = src; }); }
  function size(cv) { var d = window.devicePixelRatio || 1, w = Math.round(cv.clientWidth * d), h = Math.round(cv.clientHeight * d); if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; } return [w, h]; }

  async function load() {
    msg.textContent = 'Loading the rig...';
    await script('demo/rigby2d-runtime.js'); await script('demo/hatshepsut-rig.js'); await script('demo/hatshepsut-atlas.js');
    var d = window.HANDOFF_RIG_DEMO, R = window.Rigby; d.pages = window.HANDOFF_RIG_PAGES;
    var packed = Uint8Array.from(atob(d.gzip), function (c) { return c.charCodeAt(0); });
    d.json = await new Response(new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
    var gl = rigCanvas.getContext('webgl2', { premultipliedAlpha: true, alpha: false, antialias: true }) || rigCanvas.getContext('webgl', { premultipliedAlpha: true, alpha: false, antialias: true });
    if (!gl) throw new Error('This browser has WebGL turned off, so the rig cannot be drawn.');
    var renderer = new R.WebGLRenderer(gl), sk = R.readSkeletonJson(JSON.parse(d.json), 'Hatshepsut').skeleton;
    var atlas = R.parseAtlas(d.atlas), pages = new Map();
    for (var k = 0; k < atlas.pages.length; k++) { var n = atlas.pages[k].name; if (d.pages[n]) pages.set(n, await createImageBitmap(await image(d.pages[n]), { premultiplyAlpha: 'none' })); }
    rig = { R: R, gl: gl, renderer: renderer, sk: sk, lookup: renderer.atlasTextures(atlas, pages), pose: new R.Pose(sk), anim: sk.animations[0] };
    window.HANDOFF_RIG_DEMO = window.HANDOFF_RIG_PAGES = null; msg.textContent = '';
  }

  function unique(tri) {
    var seen = new Set(), out = [];
    for (var i = 0; i < tri.length; i += 3) for (var k = 0; k < 3; k++) {
      var a = tri[i + k], b = tri[i + (k + 1) % 3], key = a < b ? a * 65536 + b : b * 65536 + a;
      if (!seen.has(key)) { seen.add(key); out.push(a, b); }
    }
    out = Uint32Array.from(out); out.from = tri.length; return out;
  }

  function draw() {
    if (!rig) return;
    var state = frame.toFixed(3) + $('rd-wire').checked + $('rd-bones').checked + rigCanvas.clientWidth + '/' + moved; if (state === drawn) return; drawn = state;
    var near = pics.reduce(function (best, p) { return Math.abs(p.dataset.frame - frame) < Math.abs(best.dataset.frame - frame) ? p : best; });
    pics.forEach(function (p) { p.classList.toggle('near', p === near); });
    var b = size(rigCanvas), zoom = b[0] / W, gl = rig.gl, cam = { x: 0, y: H / 2, zoom: zoom };
    gl.viewport(0, 0, b[0], b[1]); gl.clearColor(0x3a / 255, 0x3b / 255, 0x3c / 255, 1); gl.clear(gl.COLOR_BUFFER_BIT);
    rig.pose.reset(rig.sk); rig.pose.apply(rig.sk, rig.anim, frame / FPS, 1);
    for (var t in nudge) { rig.pose.local[t].x += nudge[t][0]; rig.pose.local[t].y += nudge[t][1]; }   // IK targets dragged by hand
    rig.pose.updateWorld(rig.sk);
    rig.renderer.begin(b[0], b[1], cam); rig.renderer.drawSkeleton(rig.sk, rig.pose, rig.lookup, {}); rig.renderer.end();
    var c = size(wireCanvas), o = wireCanvas.getContext('2d'), dpr = window.devicePixelRatio || 1; o.clearRect(0, 0, c[0], c[1]);
    var tris = 0, pieces = 0, wire = $('rd-wire').checked, n = 0;
    if (wire) o.beginPath();
    rig.R.drawSkeletonGeometry(rig.sk, rig.pose, rig.lookup, function (tex, blend, pos, uvs, tri, light) {
      n++; if (!light || light[3] <= 0.002) return;
      pieces++; tris += tri.length / 3; if (!wire) return;
      var e = edges[n]; if (!e || e.from !== tri.length) e = edges[n] = unique(tri);   // each edge once: half the lines of triangle by triangle
      for (var i = 0; i < e.length; i += 2) {
        var p = e[i] * 2, q = e[i + 1] * 2;
        o.moveTo(pos[p] * zoom + c[0] / 2, (H / 2 - pos[p + 1]) * zoom + c[1] / 2); o.lineTo(pos[q] * zoom + c[0] / 2, (H / 2 - pos[q + 1]) * zoom + c[1] / 2);
      }
    }, {});
    if (wire) { o.strokeStyle = 'rgba(242,185,138,0.55)'; o.lineWidth = 0.6 * dpr; o.stroke(); }
    if ($('rd-bones').checked) {
      var sx = function (x) { return x * zoom + c[0] / 2; }, sy = function (y) { return (H / 2 - y) * zoom + c[1] / 2; };
      o.beginPath();
      rig.sk.bones.forEach(function (bone, i) {
        var m = rig.pose.world[i], len = bone.length || 0; if (!m || !i) return;
        var x = sx(m.tx), y = sy(m.ty); o.moveTo(x + 2 * dpr, y); o.arc(x, y, 2 * dpr, 0, 6.2832);
        if (len) { o.moveTo(x, y); o.lineTo(sx(m.tx + m.a * len), sy(m.ty + m.b * len)); }
      });
      o.strokeStyle = 'rgba(24,25,26,0.9)'; o.lineWidth = 3.2 * dpr; o.lineCap = 'round'; o.stroke();
      o.strokeStyle = '#d6b4e2'; o.lineWidth = 1.4 * dpr; o.stroke();
      targets = (rig.sk.ik || []).map(function (k) { var m = rig.pose.world[k.target]; return { i: k.target, x: sx(m.tx) / dpr, y: sy(m.ty) / dpr }; });
      targets.forEach(function (t) {                                   // IK targets: an orange handle to drag
        o.beginPath(); o.arc(t.x * dpr, t.y * dpr, 6 * dpr, 0, 6.2832); o.fillStyle = '#ff9a2e'; o.fill(); o.strokeStyle = 'rgba(24,25,26,0.9)'; o.lineWidth = 1.5 * dpr; o.stroke();
      });
    } else targets = [];
    msg.textContent = 'Playing ' + (frame + 1).toFixed(1) + ' of ' + (LAST + 1) + ' in the animation · nearest kept frame: ' + near.dataset.kept + ' of 3 · ' + rig.sk.bones.length + ' bones, ' + pieces + ' pieces, ' + tris.toLocaleString() + ' triangles';
  }

  function tick(now) {
    if (playing && rig) { frame += ((now - last) / 1000) * FPS * parseFloat($('rd-speed').value); if (frame > LAST) frame = 0; $('rd-time').value = frame; }
    last = now;
    try { draw(); } catch (e) { msg.textContent = String(e.message || e); return; }
    requestAnimationFrame(tick);
  }

  function start() {
    if (started) return; started = true;
    load().then(function () { last = performance.now(); requestAnimationFrame(tick); }).catch(function (e) { msg.textContent = String(e.message || e); });
  }
  $('rd-play').addEventListener('click', function () { playing = !playing; if (playing) { nudge = {}; moved++; } this.textContent = playing ? 'Pause' : 'Play'; });
  function pause() { playing = false; $('rd-play').textContent = 'Play'; }
  function hitTarget(e) {
    var r = wireCanvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, best = null;
    targets.forEach(function (t) { var d = Math.hypot(t.x - x, t.y - y); if (d < 24 && (!best || d < best.d)) best = { i: t.i, d: d }; });
    return best;
  }
  var stage = wireCanvas.parentNode; stage.style.touchAction = 'none';
  stage.addEventListener('pointerdown', function (e) { var hit = hitTarget(e); if (!hit) return; drag = { i: hit.i, x: e.clientX, y: e.clientY }; pause(); try { stage.setPointerCapture(e.pointerId); } catch (err) { /* still drags */ } e.preventDefault(); });
  stage.addEventListener('pointermove', function (e) {
    if (!drag) { stage.style.cursor = hitTarget(e) ? 'grab' : ''; return; }
    var zoom = rigCanvas.clientWidth / W, n = nudge[drag.i] || (nudge[drag.i] = [0, 0]);
    n[0] += (e.clientX - drag.x) / zoom; n[1] -= (e.clientY - drag.y) / zoom; drag.x = e.clientX; drag.y = e.clientY; moved++;
  });
  ['pointerup', 'pointercancel'].forEach(function (name) { stage.addEventListener(name, function () { drag = null; }); });
  $('rd-reset').addEventListener('click', function () { nudge = {}; moved++; });
  $('rd-time').addEventListener('input', function () { playing = false; $('rd-play').textContent = 'Play'; frame = parseFloat(this.value); });
  if ('IntersectionObserver' in window) new IntersectionObserver(function (seen, watcher) { if (seen.some(function (s) { return s.isIntersecting; })) { watcher.disconnect(); start(); } }, { rootMargin: '300px' }).observe(root); else start();
})();
