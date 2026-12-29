/* Falling snow for the night-sky bands (any element marked data-snow).
   Flakes drift down, swerve away from the cursor, and settle on anything marked
   data-snow-ledge until the cursor brushes them off. It is drawn on a canvas
   behind the text and never blocks a click. People who ask their device for less
   motion get a still scatter of flakes instead. */
(function () {
  "use strict";
  var KEY = "tu-snow";
  var COLUMN = 4;            // width in px of one column of settled snow
  var MAX_PILE = 9;          // tallest the settled snow gets, in px
  var REACH = 120;           // how far the cursor pushes flakes, in px
  var reduceMotion = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  var enabled = true;
  try { enabled = window.localStorage.getItem(KEY) !== "off"; } catch (error) { /* storage blocked: keep the default */ }
  var fields = [];
  var frame = 0;
  var lastTime = 0;

  function rand(min, max) { return min + Math.random() * (max - min); }

  function makeFlake(field, anywhere) {
    var depth = Math.random();                 // 0 = far and faint, 1 = near and bright
    return {
      x: rand(0, field.width),
      y: anywhere ? rand(0, field.height) : rand(-30, -4),
      r: 0.7 + depth * 2.1,
      depth: depth,
      fall: 16 + depth * 46,                   // px per second
      sway: 6 + depth * 16,
      phase: rand(0, Math.PI * 2),
      swaySpeed: rand(0.5, 1.4),
      pushX: 0,
      pushY: 0,
      alpha: 0.35 + depth * 0.6
    };
  }

  /* Settled snow thins out toward the rounded ends of a ledge. */
  function pileLimit(ledge, column) {
    var fromEnd = Math.min(column, ledge.heights.length - 1 - column);
    return MAX_PILE * Math.min(1, fromEnd / 7);
  }

  function Field(host) {
    var self = this;
    this.host = host;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "snow-canvas";
    this.canvas.setAttribute("aria-hidden", "true");
    host.insertBefore(this.canvas, host.firstChild);
    this.ctx = this.canvas.getContext("2d");
    this.flakes = [];
    this.ledges = [];
    this.pointer = { x: 0, y: 0, vx: 0, vy: 0, time: 0, active: false };
    this.onScreen = true;
    this.measure();

    host.addEventListener("pointermove", function (event) {
      var box = self.canvas.getBoundingClientRect();
      var p = self.pointer;
      var x = event.clientX - box.left, y = event.clientY - box.top;
      var now = event.timeStamp || Date.now();
      var gap = Math.max(8, now - p.time) / 1000;
      if (p.active) {
        p.vx = p.vx * 0.6 + ((x - p.x) / gap) * 0.4;
        p.vy = p.vy * 0.6 + ((y - p.y) / gap) * 0.4;
      }
      p.x = x; p.y = y; p.time = now; p.active = true;
    });
    function release() { self.pointer.active = false; self.pointer.vx = 0; self.pointer.vy = 0; }
    host.addEventListener("pointerleave", release);
    host.addEventListener("pointercancel", release);
    host.addEventListener("pointerup", function (event) { if (event.pointerType !== "mouse") release(); });

    if (window.ResizeObserver) new ResizeObserver(function () { self.measure(); self.draw(); }).observe(host);
    if (window.IntersectionObserver) {
      new IntersectionObserver(function (entries) { self.onScreen = entries[entries.length - 1].isIntersecting; }).observe(host);
    }
  }

  Field.prototype.measure = function () {
    var box = this.host.getBoundingClientRect();
    var ratio = Math.min(window.devicePixelRatio || 1, 2);
    this.width = Math.max(1, Math.round(box.width));
    this.height = Math.max(1, Math.round(box.height));
    this.canvas.width = Math.round(this.width * ratio);
    this.canvas.height = Math.round(this.height * ratio);
    this.ctx.setTransform(ratio, 0, 0, ratio, 0, 0);

    var want = Math.max(40, Math.min(220, Math.round(this.width * this.height / 3400)));
    while (this.flakes.length < want) this.flakes.push(makeFlake(this, true));
    this.flakes.length = want;

    var old = this.ledges;
    this.ledges = Array.prototype.map.call(this.host.querySelectorAll("[data-snow-ledge]"), function (node, index) {
      var rect = node.getBoundingClientRect();
      var inset = Math.min(rect.height / 2, 28);          // stay off the rounded corners
      var x0 = rect.left - box.left + inset;
      var x1 = rect.right - box.left - inset;
      var columns = Math.max(1, Math.ceil((x1 - x0) / COLUMN));
      var ledge = { x0: x0, x1: x1, y: rect.top - box.top, heights: null };
      if (old[index] && old[index].heights.length === columns) {
        ledge.heights = old[index].heights;
      } else {
        ledge.heights = new Float32Array(columns);
        var level = 1.2;                                   // a light dusting to begin with
        for (var c = 0; c < columns; c++) {
          level = Math.max(0.3, Math.min(2.6, level + rand(-0.35, 0.35)));
          ledge.heights[c] = Math.min(level, pileLimit(ledge, c));
        }
      }
      return ledge;
    });
  };

  Field.prototype.settle = function (ledge, column, amount) {
    var spread = [[0, 1], [-1, 0.6], [1, 0.6], [-2, 0.25], [2, 0.25]];
    for (var i = 0; i < spread.length; i++) {
      var c = column + spread[i][0];
      if (c < 0 || c >= ledge.heights.length) continue;
      ledge.heights[c] = Math.min(pileLimit(ledge, c), ledge.heights[c] + amount * spread[i][1]);
    }
  };

  Field.prototype.step = function (dt) {
    var p = this.pointer, i, f, l, ledge;
    var damp = Math.pow(0.08, dt);

    for (i = 0; i < this.flakes.length; i++) {
      f = this.flakes[i];
      f.phase += f.swaySpeed * dt;
      if (p.active) {
        var dx = f.x - p.x, dy = f.y - p.y, d2 = dx * dx + dy * dy;
        if (d2 < REACH * REACH) {
          var d = Math.sqrt(d2) || 1, force = 1 - d / REACH;
          f.pushX += ((dx / d) * 1500 + p.vx * 1.2) * force * dt;
          f.pushY += ((dy / d) * 1500 + p.vy * 1.2) * force * dt;
        }
      }
      f.pushX *= damp;
      f.pushY *= damp;
      var before = f.y;
      f.x += (Math.sin(f.phase) * f.sway + f.pushX) * dt;
      f.y += (f.fall + f.pushY) * dt;

      if (f.x < -6) f.x += this.width + 12; else if (f.x > this.width + 6) f.x -= this.width + 12;
      if (f.y < -40) f.y = -40;
      if (f.y > this.height + 6) { this.flakes[i] = makeFlake(this, false); continue; }

      if (f.depth > 0.45 && f.y > before) {               // only the near flakes land
        for (l = 0; l < this.ledges.length; l++) {
          ledge = this.ledges[l];
          if (f.x <= ledge.x0 || f.x >= ledge.x1) continue;
          var column = Math.min(ledge.heights.length - 1, Math.floor((f.x - ledge.x0) / COLUMN));
          var top = ledge.y - ledge.heights[column];
          if (before <= top && f.y >= top) {
            this.settle(ledge, column, f.r * 0.55);
            this.flakes[i] = makeFlake(this, false);
            break;
          }
        }
      }
    }

    if (!p.active) return;
    for (l = 0; l < this.ledges.length; l++) {            // brush settled snow off with the cursor
      ledge = this.ledges[l];
      if (p.y < ledge.y - 30 || p.y > ledge.y + 16 || p.x < ledge.x0 - 20 || p.x > ledge.x1 + 20) continue;
      var middle = Math.floor((p.x - ledge.x0) / COLUMN), removed = 0, keep = Math.pow(0.0005, dt);
      for (var c = Math.max(0, middle - 5); c <= Math.min(ledge.heights.length - 1, middle + 5); c++) {
        removed += ledge.heights[c] * (1 - keep);
        ledge.heights[c] *= keep;
      }
      if (removed > 0.3) {                                 // the brushed snow puffs back into the air
        f = this.flakes[Math.floor(Math.random() * this.flakes.length)];
        f.x = p.x + rand(-10, 10);
        f.y = ledge.y - 4;
        f.pushX = rand(-160, 160) + p.vx * 0.4;
        f.pushY = rand(-260, -90);
      }
    }
  };

  Field.prototype.draw = function () {
    var ctx = this.ctx, i, f;
    ctx.clearRect(0, 0, this.width, this.height);
    if (!enabled) return;
    ctx.fillStyle = "#fff";
    for (i = 0; i < this.flakes.length; i++) {
      f = this.flakes[i];
      ctx.globalAlpha = f.alpha;
      ctx.beginPath();
      ctx.arc(f.x, f.y, f.r, 0, 6.2832);
      ctx.fill();
    }
    ctx.globalAlpha = 0.97;
    for (i = 0; i < this.ledges.length; i++) {
      var ledge = this.ledges[i], base = ledge.y + 1, px = ledge.x0, py = base;
      ctx.beginPath();
      ctx.moveTo(px, py);
      for (var c = 0; c < ledge.heights.length; c++) {
        var x = ledge.x0 + (c + 0.5) * COLUMN, y = base - ledge.heights[c];
        ctx.quadraticCurveTo(px, py, (px + x) / 2, (py + y) / 2);
        px = x; py = y;
      }
      ctx.quadraticCurveTo(px, py, ledge.x1, base);
      ctx.closePath();
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  };

  function tick(now) {
    frame = 0;
    if (!enabled || document.hidden) return;
    var dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
    lastTime = now;
    for (var i = 0; i < fields.length; i++) {
      if (!fields[i].onScreen) continue;
      fields[i].step(dt);
      fields[i].draw();
    }
    frame = window.requestAnimationFrame(tick);
  }

  function start() {
    fields.forEach(function (field) { field.draw(); });
    if (frame || !enabled || reduceMotion || !fields.length) return;
    lastTime = window.performance.now();
    frame = window.requestAnimationFrame(tick);
  }

  function syncToggles() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-snow-toggle]"), function (button) {
      button.setAttribute("aria-pressed", enabled ? "true" : "false");
      var label = button.querySelector("[data-snow-label]");
      if (label) label.textContent = enabled ? "Snow on" : "Snow off";
    });
  }

  function setEnabled(on) {
    enabled = on;
    try { window.localStorage.setItem(KEY, on ? "on" : "off"); } catch (error) { /* not saved, still works */ }
    if (!on && frame) { window.cancelAnimationFrame(frame); frame = 0; }
    syncToggles();
    start();
  }

  Array.prototype.forEach.call(document.querySelectorAll("[data-snow]"), function (host) { fields.push(new Field(host)); });
  Array.prototype.forEach.call(document.querySelectorAll("[data-snow-toggle]"), function (button) {
    button.addEventListener("click", function () { setEnabled(!enabled); });
  });
  document.addEventListener("visibilitychange", start);
  syncToggles();
  start();
})();
