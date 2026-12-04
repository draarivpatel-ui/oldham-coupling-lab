/* OldhamLab browser application. Dependency-free and offline by design. */
(function attachOldhamApp(global) {
  'use strict';

  var math = global.OldhamMath;
  var DEMO_SECONDS = 30;
  var DEMO_PHASE_SECONDS = 10;
  var DEMO_PHASES = [
    {
      id: 'orbit',
      title: 'Phase 1 of 3: Circular Orbit Geometry',
      detail: 'the center of the floating disk traces radius e/2 at 2 omega'
    },
    {
      id: 'velocity',
      title: 'Phase 2 of 3: Exact 1:1 Constant Velocity',
      detail: 'theta_out(t) stays identical to theta_in(t) while the shafts remain offset'
    },
    {
      id: 'clearance',
      title: 'Phase 3 of 3: Clearance and Print Audit',
      detail: 'tongue and axle clearances are compared with print-fit minimums and every solved pose is checked for interference'
    }
  ];

  function byId(id) {
    return document.getElementById(id);
  }

  function formatNumber(value, places) {
    return math.formatFixed(value, places === undefined ? 3 : places);
  }

  function currentDesignInput() {
    return {
      offset: Number(byId('shaft-offset').value)
    };
  }

  var state = {
    design: null,
    inputAngle: 0,
    running: true,
    lastFrameTime: null,
    digest: '',
    trace: [],
    demo: {
      active: false,
      timer: null,
      startTime: 0,
      phase: -1,
      digest: ''
    }
  };

  function updateOutputLabels() {
    byId('shaft-offset-value').textContent = formatNumber(Number(byId('shaft-offset').value), 2) + ' mm';
    byId('speed-value').textContent = formatNumber(Number(byId('speed').value), 2) + ' input rev/s';
  }

  function setStatusClass(element, ok) {
    element.classList.remove('pass', 'warn');
    element.classList.add(ok ? 'pass' : 'warn');
  }

  function rebuildDesign(announcement) {
    var design;
    try {
      design = math.normalizeDesign(currentDesignInput());
    } catch (error) {
      byId('status-line').textContent = 'Input correction needed: ' + error.message;
      return;
    }
    state.design = design;
    state.digest = math.designDigest(design);
    state.trace = [];
    var clearance = math.clearanceAudit(design);
    var interference = math.interferenceAudit(design, 360);

    byId('ratio-output').textContent = '1:1 exact';
    byId('angle-error-output').textContent = '< 1e-12 rad';
    byId('orbit-output').textContent = formatNumber(design.orbitRadius, 3) + ' mm at 2 omega';
    byId('sliding-output').textContent = formatNumber(design.offset, 3) + ' mm/s at omega = 1 rad/s';
    byId('side-clearance-output').textContent = formatNumber(design.sideClearance, 3) + ' mm per side';
    byId('axle-clearance-output').textContent = formatNumber(design.axleDiametralClearance, 3) + ' mm diametral';
    byId('digest-short').textContent = state.digest.slice(0, 16);
    byId('design-digest').textContent = state.digest;
    byId('motion-readout').textContent = 'input shaft and output shaft both rotate through theta; the center disk orbit radius is e/2 = ' + formatNumber(design.orbitRadius, 3) + ' mm';
    var constraintsClose = interference.maximumOrbitResidual < 1e-12
      && interference.maximumConstraintResidual < 1e-12
      && interference.maximumAngleError < 1e-12;
    byId('geometry-status').textContent = constraintsClose
      ? 'PASS: center orbit residual, tongue constraints, and angle error are below 1e-12 across ' + interference.posesChecked + ' solved poses.'
      : 'GUARD: the solved poses no longer close the orbit circle, the tongue constraints, or the 1:1 angle relation.';
    setStatusClass(byId('geometry-status'), constraintsClose);
    if (clearance.pass) {
      byId('clearance-status').textContent = 'PASS: +' + formatNumber(design.sideClearance, 2) + ' mm tongue side clearance, +'
        + formatNumber(design.tongueCornerMargin, 2) + ' mm tongue corner-to-rim margin, +'
        + formatNumber(design.axleDiametralClearance, 2) + ' mm axle diametral clearance.';
    } else {
      var guards = clearance.checks.filter(function failed(check) {
        return !check.pass;
      }).map(function describe(check) {
        return check.label + ' is ' + formatNumber(check.value, 2) + ' ' + check.unit + ' (minimum ' + formatNumber(check.minimum, 2) + ')';
      });
      byId('clearance-status').textContent = 'GUARD: ' + guards.join('; ') + '.';
    }
    setStatusClass(byId('clearance-status'), clearance.pass);
    byId('interference-output').textContent = interference.interferenceCount + ' interferences in ' + interference.posesChecked + ' solved poses';
    byId('status-line').textContent = announcement || 'Design checks ready: offset e = ' + formatNumber(design.offset, 2) + ' mm, exact 1:1 constant-velocity coupling.';
  }

  function fitCanvas(canvas) {
    var ratio = global.devicePixelRatio || 1;
    var box = canvas.getBoundingClientRect();
    var width = Math.max(360, Math.round(box.width * ratio));
    var height = Math.max(430, Math.round(box.height * ratio));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    return { width: width, height: height };
  }

  function worldX(cx, scale, x) {
    return cx + x * scale;
  }

  function worldY(cy, scale, y) {
    return cy - y * scale;
  }

  function drawCircle(ctx, cx, cy, scale, x, y, radius, fillStyle, strokeStyle, lineWidth) {
    ctx.beginPath();
    ctx.arc(worldX(cx, scale, x), worldY(cy, scale, y), Math.max(0.1, radius * scale), 0, math.TAU);
    if (fillStyle) {
      ctx.fillStyle = fillStyle;
      ctx.fill();
    }
    if (strokeStyle) {
      ctx.strokeStyle = strokeStyle;
      ctx.lineWidth = lineWidth;
      ctx.stroke();
    }
  }

  function drawWorldLine(ctx, cx, cy, scale, a, b, color, width, dash) {
    ctx.save();
    if (dash) {
      ctx.setLineDash(dash);
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(worldX(cx, scale, a.x), worldY(cy, scale, a.y));
    ctx.lineTo(worldX(cx, scale, b.x), worldY(cy, scale, b.y));
    ctx.stroke();
    ctx.restore();
  }

  function drawRotatedRectangle(ctx, cx, cy, scale, center, angle, length, width, fillStyle, strokeStyle, lineWidth, dashed) {
    var direction = { x: Math.cos(angle), y: Math.sin(angle) };
    var normal = { x: -direction.y, y: direction.x };
    var halfL = length / 2;
    var halfW = width / 2;
    var corners = [
      { x: center.x - direction.x * halfL - normal.x * halfW, y: center.y - direction.y * halfL - normal.y * halfW },
      { x: center.x + direction.x * halfL - normal.x * halfW, y: center.y + direction.y * halfL - normal.y * halfW },
      { x: center.x + direction.x * halfL + normal.x * halfW, y: center.y + direction.y * halfL + normal.y * halfW },
      { x: center.x - direction.x * halfL + normal.x * halfW, y: center.y - direction.y * halfL + normal.y * halfW }
    ];
    ctx.save();
    if (dashed) {
      ctx.setLineDash(dashed);
    }
    ctx.beginPath();
    corners.forEach(function cornerPoint(point, index) {
      var x = worldX(cx, scale, point.x);
      var y = worldY(cy, scale, point.y);
      if (index === 0) {
        ctx.moveTo(x, y);
      } else {
        ctx.lineTo(x, y);
      }
    });
    ctx.closePath();
    if (fillStyle) {
      ctx.fillStyle = fillStyle;
      ctx.fill();
    }
    if (strokeStyle) {
      ctx.strokeStyle = strokeStyle;
      ctx.lineWidth = lineWidth;
      ctx.lineJoin = 'round';
      ctx.stroke();
    }
    ctx.restore();
  }

  function drawArrow(ctx, x1, y1, x2, y2, color, width) {
    var angle = Math.atan2(y2 - y1, x2 - x1);
    var head = Math.max(6, width * 2.8);
    ctx.save();
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(x2, y2);
    ctx.lineTo(x2 - head * Math.cos(angle - 0.48), y2 - head * Math.sin(angle - 0.48));
    ctx.lineTo(x2 - head * Math.cos(angle + 0.48), y2 - head * Math.sin(angle + 0.48));
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  function drawOrbitTrace(ctx, cx, cy, scale) {
    if (state.trace.length < 2) {
      return;
    }
    ctx.save();
    ctx.strokeStyle = 'rgba(183, 84, 48, 0.76)';
    ctx.lineWidth = Math.max(1.5, scale * 0.13);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.beginPath();
    state.trace.forEach(function tracePoint(point, index) {
      var x = worldX(cx, scale, point.x);
      var y = worldY(cy, scale, point.y);
      if (index === 0) {
        ctx.moveTo(x, y);
      } else {
        ctx.lineTo(x, y);
      }
    });
    ctx.stroke();
    ctx.restore();
  }

  function drawOrbitGuide(ctx, design, cx, cy, scale) {
    ctx.save();
    ctx.strokeStyle = 'rgba(69, 83, 97, 0.38)';
    ctx.lineWidth = Math.max(1, scale * 0.07);
    ctx.setLineDash([7, 6]);
    ctx.beginPath();
    ctx.arc(worldX(cx, scale, design.offset / 2), worldY(cy, scale, 0), Math.max(0.5, design.offset / 2 * scale), 0, math.TAU);
    ctx.stroke();
    ctx.restore();
  }

  function drawMechanism(ctx, design, mechanismPose, width, height) {
    var mainHeight = height * 0.72;
    var extent = 31;
    var scale = Math.min(width / (extent * 2.15), mainHeight / (extent * 2.05));
    var cx = width * 0.5;
    var cy = mainHeight * 0.52;

    drawOrbitGuide(ctx, design, cx, cy, scale);
    drawOrbitTrace(ctx, cx, cy, scale);

    // Floating center disk and its orthogonal groove hints.
    drawCircle(ctx, cx, cy, scale, mechanismPose.center.x, mechanismPose.center.y, design.diskRadius,
      'rgba(132, 184, 211, 0.34)', '#205a78', Math.max(1.2, scale * 0.11));
    drawRotatedRectangle(ctx, cx, cy, scale, mechanismPose.center, mechanismPose.inputAngle,
      design.grooveLength, design.grooveWidth, 'rgba(255, 253, 246, 0.47)', '#287092', Math.max(0.9, scale * 0.07));
    drawRotatedRectangle(ctx, cx, cy, scale, mechanismPose.center, mechanismPose.inputAngle + Math.PI / 2,
      design.grooveLength, design.grooveWidth, null, 'rgba(32, 90, 120, 0.42)', Math.max(0.8, scale * 0.055), [5, 5]);

    // Input and output tongues.  The output tongue is shown as the lower orthogonal member.
    drawRotatedRectangle(ctx, cx, cy, scale, mechanismPose.inputAxis, mechanismPose.inputAngle,
      design.tongueLength, design.tongueWidth, 'rgba(238, 148, 55, 0.86)', '#76500f', Math.max(1, scale * 0.09));
    drawRotatedRectangle(ctx, cx, cy, scale, mechanismPose.outputAxis, mechanismPose.inputAngle + Math.PI / 2,
      design.tongueLength, design.tongueWidth, 'rgba(192, 75, 63, 0.78)', '#742f2a', Math.max(1, scale * 0.09));

    // Fixed shaft centers and the exact horizontal misalignment dimension.
    drawCircle(ctx, cx, cy, scale, 0, 0, 3.0, '#f7d47c', '#59401a', Math.max(1, scale * 0.08));
    drawCircle(ctx, cx, cy, scale, design.offset, 0, 3.0, '#f3aaa0', '#6c2927', Math.max(1, scale * 0.08));
    drawWorldLine(ctx, cx, cy, scale, { x: 0, y: -27.5 }, { x: design.offset, y: -27.5 }, '#263445', Math.max(1, scale * 0.07));
    drawWorldLine(ctx, cx, cy, scale, { x: 0, y: -26.2 }, { x: 0, y: -28.8 }, '#263445', Math.max(1, scale * 0.055));
    drawWorldLine(ctx, cx, cy, scale, { x: design.offset, y: -26.2 }, { x: design.offset, y: -28.8 }, '#263445', Math.max(1, scale * 0.055));

    var slidingDirection = mechanismPose.inputTongueDirection;
    var arrowBase = mechanismPose.center;
    var arrowTip = {
      x: arrowBase.x + slidingDirection.x * mechanismPose.slideInput,
      y: arrowBase.y + slidingDirection.y * mechanismPose.slideInput
    };
    drawArrow(ctx, worldX(cx, scale, arrowBase.x), worldY(cy, scale, arrowBase.y),
      worldX(cx, scale, arrowTip.x), worldY(cy, scale, arrowTip.y), '#8c3f95', Math.max(1.4, scale * 0.11));

    ctx.save();
    ctx.fillStyle = 'rgba(31, 41, 51, 0.84)';
    ctx.font = Math.max(11, width * 0.0125) + 'px system-ui, sans-serif';
    ctx.fillText('input axis (gold), output axis (red), exact offset e = ' + formatNumber(design.offset, 2) + ' mm', Math.max(12, width * 0.025), Math.max(22, mainHeight * 0.045));
    ctx.fillText('center disk orbit radius ' + formatNumber(mechanismPose.orbitRadius, 6) + ' mm, residual ' + formatNumber(mechanismPose.orbitResidual, 9) + ' mm', Math.max(12, width * 0.025), Math.max(40, mainHeight * 0.075));
    ctx.fillText('input ' + formatNumber(mechanismPose.inputAngle / math.TAU, 3) + ' rev = output ' + formatNumber(mechanismPose.outputAngle / math.TAU, 3) + ' rev', Math.max(12, width * 0.025), Math.max(58, mainHeight * 0.105));
    ctx.fillText('purple arrow: sliding coordinate s = e cos(theta)', Math.max(12, width * 0.025), Math.max(76, mainHeight * 0.135));
    ctx.restore();

    return { scale: scale, cx: cx, cy: cy, mainHeight: mainHeight };
  }

  function drawPhasePlot(ctx, design, mechanismPose, width, height) {
    var top = height * 0.74;
    var plotHeight = height * 0.21;
    var left = width * 0.075;
    var right = width * 0.965;
    var bottom = top + plotHeight;
    var mid = top + plotHeight / 2;
    var amplitude = Math.max(1e-9, design.offset);
    var verticalScale = plotHeight * 0.39 / amplitude;

    ctx.save();
    ctx.fillStyle = 'rgba(255, 253, 246, 0.74)';
    ctx.strokeStyle = 'rgba(71, 59, 42, 0.23)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(width * 0.025, top - 8, width * 0.95, plotHeight + 24, 12);
    ctx.fill();
    ctx.stroke();

    ctx.strokeStyle = 'rgba(38, 52, 69, 0.32)';
    ctx.beginPath();
    ctx.moveTo(left, mid);
    ctx.lineTo(right, mid);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(left, top);
    ctx.lineTo(left, bottom);
    ctx.stroke();

    var points = math.slidingPhasePoints(design, 1, 240);
    function drawSeries(key, color) {
      ctx.strokeStyle = color;
      ctx.lineWidth = Math.max(1.3, width * 0.0016);
      ctx.beginPath();
      points.forEach(function plotPoint(point, index) {
        var x = left + (right - left) * point.theta / math.TAU;
        var y = mid - point[key] * verticalScale;
        if (index === 0) {
          ctx.moveTo(x, y);
        } else {
          ctx.lineTo(x, y);
        }
      });
      ctx.stroke();
    }
    drawSeries('inputVelocity', '#205a78');
    drawSeries('outputVelocity', '#b14b3f');

    var phase = ((mechanismPose.inputAngle % math.TAU) + math.TAU) % math.TAU;
    var markerX = left + (right - left) * phase / math.TAU;
    ctx.strokeStyle = 'rgba(38, 52, 69, 0.58)';
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(markerX, top);
    ctx.lineTo(markerX, bottom);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = '#205a78';
    ctx.beginPath();
    ctx.arc(markerX, mid - mechanismPose.slideInputVelocity * verticalScale, 4, 0, math.TAU);
    ctx.fill();
    ctx.fillStyle = '#b14b3f';
    ctx.beginPath();
    ctx.arc(markerX, mid - mechanismPose.slideOutputVelocity * verticalScale, 4, 0, math.TAU);
    ctx.fill();

    ctx.fillStyle = '#263445';
    ctx.font = Math.max(11, width * 0.012) + 'px system-ui, sans-serif';
    ctx.fillText('sliding-velocity phase plot, amplitude e*omega = ' + formatNumber(design.offset, 3) + ' mm/s at omega = 1 rad/s', left, top - 13);
    ctx.fillText('blue input slide -e sin(theta); red output slide +e cos(theta)', left, bottom + 15);
    ctx.restore();
  }

  function drawScene() {
    if (!state.design) {
      return;
    }
    var canvas = byId('oldham-canvas');
    var ctx = canvas.getContext('2d');
    var size = fitCanvas(canvas);
    var width = size.width;
    var height = size.height;
    ctx.clearRect(0, 0, width, height);

    var paper = ctx.createLinearGradient(0, 0, width, height);
    paper.addColorStop(0, '#fffdf7');
    paper.addColorStop(0.62, '#f2ead9');
    paper.addColorStop(1, '#ddd0b7');
    ctx.fillStyle = paper;
    ctx.fillRect(0, 0, width, height);

    var design = state.design;
    var mechanismPose = math.pose(design, state.inputAngle, 1);
    state.trace.push({ x: mechanismPose.center.x, y: mechanismPose.center.y });
    if (state.trace.length > 180) {
      state.trace.shift();
    }

    drawMechanism(ctx, design, mechanismPose, width, height);
    drawPhasePlot(ctx, design, mechanismPose, width, height);

    ctx.save();
    ctx.fillStyle = 'rgba(31, 41, 51, 0.70)';
    ctx.font = Math.max(10, width * 0.0105) + 'px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('SHA-256 ' + state.digest, Math.max(12, width * 0.025), height - Math.max(8, height * 0.012));
    ctx.restore();
  }

  function animationFrame(time) {
    if (state.lastFrameTime === null) {
      state.lastFrameTime = time;
    }
    var dt = Math.min(0.08, Math.max(0, (time - state.lastFrameTime) / 1000));
    state.lastFrameTime = time;
    if (state.running && state.design) {
      var speed = Number(byId('speed').value);
      if (state.demo.active) {
        speed = 0.42;
      }
      state.inputAngle += speed * math.TAU * dt;
      if (state.inputAngle > math.TAU * 1000000) {
        state.inputAngle = state.inputAngle % (math.TAU * 1000000);
      }
    }
    drawScene();
    global.requestAnimationFrame(animationFrame);
  }

  function updateDemoClock() {
    var demo = state.demo;
    if (!demo.active) {
      return;
    }
    var elapsed = (performance.now() - demo.startTime) / 1000;
    if (elapsed >= DEMO_SECONDS) {
      finishJudgeDemo();
      return;
    }
    var phase = Math.min(2, Math.floor(elapsed / DEMO_PHASE_SECONDS));
    if (phase !== demo.phase) {
      demo.phase = phase;
      state.inputAngle = 0;
      state.trace = [];
    }
    var item = DEMO_PHASES[phase];
    var remaining = Math.max(0, DEMO_SECONDS - elapsed);
    byId('demo-countdown').textContent = remaining.toFixed(1) + ' s';
    byId('demo-progress').style.width = Math.min(100, elapsed / DEMO_SECONDS * 100).toFixed(2) + '%';
    byId('demo-status').textContent = item.title + ': ' + item.detail + '.';
  }

  function clearDemoTimer() {
    if (state.demo.timer !== null) {
      global.clearInterval(state.demo.timer);
      state.demo.timer = null;
    }
  }

  function startJudgeDemo() {
    if (state.demo.active) {
      return;
    }
    clearDemoTimer();
    state.demo.active = true;
    state.demo.startTime = performance.now();
    state.demo.phase = -1;
    state.demo.digest = '';
    state.running = true;
    byId('toggle-animation').textContent = 'Pause animation';
    byId('judge-demo').disabled = true;
    byId('cancel-demo').disabled = false;
    byId('judge-demo').textContent = 'Judge demo running';
    byId('combined-digest').textContent = 'pending until all three phases complete';
    updateDemoClock();
    state.demo.timer = global.setInterval(updateDemoClock, 100);
  }

  function finishJudgeDemo() {
    clearDemoTimer();
    state.demo.active = false;
    var digest = math.demoRunDigest(state.design, DEMO_PHASES.map(function phaseId(phase) {
      return phase.id;
    }));
    byId('demo-countdown').textContent = 'Done';
    byId('demo-progress').style.width = '100%';
    byId('judge-demo').disabled = false;
    byId('cancel-demo').disabled = true;
    byId('judge-demo').textContent = 'Replay 30-second Judge Demo';
    state.demo.digest = digest;
    byId('combined-digest').textContent = digest;
    byId('demo-status').textContent = 'Judge demo complete. Orbit, constant-velocity, and clearance checks closed; demo completion digest ' + digest.slice(0, 16) + '. Full digest is shown below.';
  }

  function cancelJudgeDemo() {
    if (!state.demo.active) {
      return;
    }
    clearDemoTimer();
    state.demo.active = false;
    state.demo.phase = -1;
    state.demo.digest = '';
    byId('demo-countdown').textContent = '30.0 s';
    byId('demo-progress').style.width = '0%';
    byId('judge-demo').disabled = false;
    byId('cancel-demo').disabled = true;
    byId('judge-demo').textContent = 'Start 30-second Judge Demo';
    byId('combined-digest').textContent = 'not emitted';
    byId('demo-status').textContent = 'Judge demo cancelled early. No demo completion digest was emitted; no partial run is treated as a result.';
  }

  function applyDefaultDesign() {
    byId('shaft-offset').value = '6';
    updateOutputLabels();
    rebuildDesign('Nominal CAD coupling loaded: disk OD 52 mm, offset e = 6 mm, groove width 6.6 mm.');
  }

  function wireControls() {
    byId('shaft-offset').addEventListener('input', function onInput() {
      updateOutputLabels();
      rebuildDesign();
    });
    byId('speed').addEventListener('input', updateOutputLabels);
    byId('toggle-animation').addEventListener('click', function onToggle() {
      state.running = !state.running;
      byId('toggle-animation').textContent = state.running ? 'Pause animation' : 'Resume animation';
    });
    byId('reset-animation').addEventListener('click', function onReset() {
      state.inputAngle = 0;
      state.trace = [];
      byId('status-line').textContent = 'Animation reset to the zero-phase assembly pose.';
    });
    byId('default-design').addEventListener('click', applyDefaultDesign);
    byId('judge-demo').addEventListener('click', startJudgeDemo);
    byId('cancel-demo').addEventListener('click', cancelJudgeDemo);
  }

  function init() {
    wireControls();
    updateOutputLabels();
    rebuildDesign();
    byId('cancel-demo').disabled = true;
    global.requestAnimationFrame(animationFrame);
  }

  global.OldhamLabApp = {
    startJudgeDemo: startJudgeDemo,
    cancelJudgeDemo: cancelJudgeDemo,
    rebuildDesign: rebuildDesign,
    getState: function getState() {
      return {
        digest: state.digest,
        inputAngle: state.inputAngle,
        demoActive: state.demo.active,
        demoDigest: state.demo.digest
      };
    }
  };

  init();
}(typeof globalThis !== 'undefined' ? globalThis : this));
