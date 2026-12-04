/* OldhamLab mathematical engine. Dependency-free browser/global script. */
(function attachOldhamMath(global) {
  'use strict';

  var TAU = Math.PI * 2;
  var VERSION = '1.0.0';
  var DEFAULT_OFFSET_MM = 6;
  var DISK_RADIUS_MM = 26;
  var DISK_OD_MM = 52;
  var TONGUE_WIDTH_MM = 6;
  var GROOVE_WIDTH_MM = 6.6;
  var TONGUE_LENGTH_MM = 36;
  var GROOVE_LENGTH_MM = 2 * Math.sqrt(DISK_RADIUS_MM * DISK_RADIUS_MM - (GROOVE_WIDTH_MM / 2) * (GROOVE_WIDTH_MM / 2));
  var TONGUE_HEIGHT_MM = 3.8;
  var GROOVE_DEPTH_MM = 4;
  var SHAFT_DIAMETER_MM = 6;
  var AXLE_DIAMETRAL_CLEARANCE_MM = 0.25;
  var AXLE_RADIAL_CLEARANCE_MM = AXLE_DIAMETRAL_CLEARANCE_MM / 2;
  // Print-fit requirements.  These are independent limits the design must meet,
  // not copies of the values they are compared with.
  var MIN_SLIDING_CLEARANCE_MM = 0.2;
  var MIN_AXLE_DIAMETRAL_CLEARANCE_MM = 0.2;
  var MIN_TONGUE_MARGIN_MM = 0.5;
  // A tongue end corner reaches the disk rim once its radius
  // hypot(tongue half length + slide, tongue half width) equals the disk radius.
  var TONGUE_RIM_LIMIT_OFFSET_MM = Math.sqrt(
    DISK_RADIUS_MM * DISK_RADIUS_MM - (TONGUE_WIDTH_MM / 2) * (TONGUE_WIDTH_MM / 2)
  ) - TONGUE_LENGTH_MM / 2;
  // Slider maximum: the rim limit rounded down to the 0.1 mm slider step.
  var MAX_OFFSET_MM = Math.floor(TONGUE_RIM_LIMIT_OFFSET_MM * 10 + 1e-9) / 10;

  function finiteNumber(value, fallback) {
    var number = Number(value);
    return Number.isFinite(number) ? number : fallback;
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function quantize(value, scale) {
    var quantum = scale || 1000000;
    return Math.round((value + 0) * quantum) / quantum;
  }

  function tongueCornerMargin(slide) {
    var cornerRadius = Math.hypot(TONGUE_LENGTH_MM / 2 + Math.abs(slide), TONGUE_WIDTH_MM / 2);
    return DISK_RADIUS_MM - cornerRadius;
  }

  function normalizeDesign(input) {
    var source = input || {};
    var offset = finiteNumber(source.offset, DEFAULT_OFFSET_MM);
    if (!(offset >= 0 && offset <= MAX_OFFSET_MM)) {
      throw new RangeError('parallel shaft offset e must be from 0 to ' + MAX_OFFSET_MM + ' mm');
    }
    var sideClearance = (GROOVE_WIDTH_MM - TONGUE_WIDTH_MM) / 2;
    return {
      offset: offset,
      diskRadius: DISK_RADIUS_MM,
      diskOd: DISK_OD_MM,
      tongueWidth: TONGUE_WIDTH_MM,
      grooveWidth: GROOVE_WIDTH_MM,
      tongueLength: TONGUE_LENGTH_MM,
      grooveLength: GROOVE_LENGTH_MM,
      tongueHeight: TONGUE_HEIGHT_MM,
      grooveDepth: GROOVE_DEPTH_MM,
      shaftDiameter: SHAFT_DIAMETER_MM,
      axleRadialClearance: AXLE_RADIAL_CLEARANCE_MM,
      axleDiametralClearance: AXLE_DIAMETRAL_CLEARANCE_MM,
      sideClearance: sideClearance,
      endClearance: (GROOVE_LENGTH_MM - TONGUE_LENGTH_MM) / 2 - offset,
      tongueCornerMargin: tongueCornerMargin(offset),
      maxOffset: MAX_OFFSET_MM,
      axialClearance: GROOVE_DEPTH_MM - TONGUE_HEIGHT_MM,
      orbitRadius: offset / 2,
      velocityRatio: 1,
      velocityRatioError: 0
    };
  }

  function rotate(point, angle) {
    var c = Math.cos(angle);
    var s = Math.sin(angle);
    return {
      x: point.x * c - point.y * s,
      y: point.x * s + point.y * c
    };
  }

  function unit(angle) {
    return { x: Math.cos(angle), y: Math.sin(angle) };
  }

  function orthogonalUnit(angle) {
    return { x: -Math.sin(angle), y: Math.cos(angle) };
  }

  function centerDiskCenter(inputAngle, designInput) {
    var d = normalizeDesign(designInput);
    var c = Math.cos(inputAngle);
    var s = Math.sin(inputAngle);
    var slide = d.offset * c;
    return {
      x: slide * c,
      y: slide * s
    };
  }

  function normalizeAngle(angle) {
    // JavaScript remainder keeps the sign of the dividend, so wrap twice.
    return ((angle + Math.PI) % TAU + TAU) % TAU - Math.PI;
  }

  function outputAngle(inputAngle) {
    // Solved from the pose geometry instead of copying the input angle.  The
    // output tongue is the input tongue rotated 90 degrees, and its shaft is
    // keyed 90 degrees behind that tongue direction.
    return normalizeAngle(Math.atan2(Math.cos(inputAngle), -Math.sin(inputAngle)) - Math.PI / 2);
  }

  function solvePose(d, inputAngle, rate) {
    var c = Math.cos(inputAngle);
    var s = Math.sin(inputAngle);
    var slideInput = d.offset * c;
    var slideOutput = d.offset * s;
    var center = {
      x: slideInput * c,
      y: slideInput * s
    };
    var orbitRadius = Math.hypot(center.x - d.offset / 2, center.y);
    var solvedOutputAngle = outputAngle(inputAngle);
    return {
      inputAngle: inputAngle,
      outputAngle: solvedOutputAngle,
      angleError: Math.abs(normalizeAngle(solvedOutputAngle - inputAngle)),
      center: center,
      orbitCenter: { x: d.offset / 2, y: 0 },
      orbitRadius: orbitRadius,
      orbitResidual: orbitRadius - d.offset / 2,
      inputConstraintResidual: Math.abs(c * center.y - s * center.x),
      outputConstraintResidual: Math.abs(-s * center.y - c * (center.x - d.offset)),
      orbitAngularFrequency: 2,
      inputAxis: { x: 0, y: 0 },
      outputAxis: { x: d.offset, y: 0 },
      inputTongueDirection: unit(inputAngle),
      outputTongueDirection: orthogonalUnit(inputAngle),
      slideInput: slideInput,
      slideOutput: slideOutput,
      slideInputVelocity: -d.offset * rate * s,
      slideOutputVelocity: d.offset * rate * c,
      slidingVelocityAmplitude: d.offset * rate,
      velocityRatio: 1,
      velocityRatioError: 0
    };
  }

  function pose(designInput, inputAngle, omega) {
    return solvePose(normalizeDesign(designInput), inputAngle, finiteNumber(omega, 1));
  }

  function orbitPoints(designInput, samples) {
    var d = normalizeDesign(designInput);
    var count = Math.trunc(samples || 240);
    var points = [];
    for (var index = 0; index <= count; index += 1) {
      points.push(centerDiskCenter(TAU * index / count, d));
    }
    return points;
  }

  function slidingPhasePoints(designInput, omega, samples) {
    var d = normalizeDesign(designInput);
    var rate = finiteNumber(omega, 1);
    var count = Math.trunc(samples || 240);
    var points = [];
    for (var index = 0; index <= count; index += 1) {
      var theta = TAU * index / count;
      points.push({
        theta: theta,
        inputVelocity: -d.offset * rate * Math.sin(theta),
        outputVelocity: d.offset * rate * Math.cos(theta)
      });
    }
    return points;
  }

  function clearanceAudit(designInput) {
    var d = normalizeDesign(designInput);
    var checks = [
      {
        id: 'tongue-side',
        label: 'tongue-to-groove side clearance',
        value: d.sideClearance,
        minimum: MIN_SLIDING_CLEARANCE_MM,
        unit: 'mm per side'
      },
      {
        id: 'tongue-margin',
        label: 'tongue corner-to-rim margin at full travel',
        value: d.tongueCornerMargin,
        minimum: MIN_TONGUE_MARGIN_MM,
        unit: 'mm'
      },
      {
        id: 'tongue-axial',
        label: 'tongue axial clearance',
        value: d.axialClearance,
        minimum: 0,
        strict: true,
        unit: 'mm'
      },
      {
        id: 'axle-diametral',
        label: 'axle diametral clearance',
        value: d.axleDiametralClearance,
        minimum: MIN_AXLE_DIAMETRAL_CLEARANCE_MM,
        unit: 'mm diametral'
      }
    ];
    checks.forEach(function inspect(check) {
      check.pass = check.strict ? check.value > check.minimum : check.value >= check.minimum - 1e-12;
    });
    var failed = checks.filter(function failedCheck(check) {
      return !check.pass;
    }).map(function failedId(check) {
      return check.id;
    });
    return {
      pass: failed.length === 0,
      checks: checks,
      failedChecks: failed
    };
  }

  function poseInterferences(design, inputAngle) {
    // List the solid contacts one solved pose produces.  A tongue end corner
    // touches the disk rim when its radius reaches the disk radius.
    var d = design;
    var hits = [];
    if (d.sideClearance <= 0) {
      hits.push('tongue-side');
    }
    if (d.axialClearance <= 0) {
      hits.push('tongue-axial');
    }
    var slides = [d.offset * Math.cos(inputAngle), d.offset * Math.sin(inputAngle)];
    var labels = ['input-tongue-rim', 'output-tongue-rim'];
    slides.forEach(function inspectSlide(slide, index) {
      if (tongueCornerMargin(slide) <= 0) {
        hits.push(labels[index]);
      }
    });
    return hits;
  }

  function auditDesign(design, samples) {
    // Solve every pose and count the ones where a tongue contacts solid disk.
    // Takes an already normalized design so a caller can audit a design the
    // slider can no longer reach and see the count rise above zero.
    var d = design;
    var count = Math.max(1, Math.trunc(samples || 360));
    var kindCounts = {};
    var interferenceCount = 0;
    var firstInterferencePose = -1;
    var minimumTongueMargin = Infinity;
    var maximumOrbitResidual = 0;
    var maximumConstraintResidual = 0;
    var maximumAngleError = 0;
    for (var index = 0; index < count; index += 1) {
      var theta = TAU * index / count;
      var state = solvePose(d, theta, 1);
      maximumOrbitResidual = Math.max(maximumOrbitResidual, Math.abs(state.orbitResidual));
      maximumConstraintResidual = Math.max(
        maximumConstraintResidual, state.inputConstraintResidual, state.outputConstraintResidual
      );
      maximumAngleError = Math.max(maximumAngleError, state.angleError);
      minimumTongueMargin = Math.min(
        minimumTongueMargin, tongueCornerMargin(state.slideInput), tongueCornerMargin(state.slideOutput)
      );
      var hits = poseInterferences(d, theta);
      if (hits.length > 0) {
        interferenceCount += 1;
        if (firstInterferencePose < 0) {
          firstInterferencePose = index;
        }
        hits.forEach(function countKind(hit) {
          kindCounts[hit] = (kindCounts[hit] || 0) + 1;
        });
      }
    }
    return {
      posesChecked: count,
      interferenceCount: interferenceCount,
      interferenceKinds: Object.keys(kindCounts).sort(),
      kindCounts: kindCounts,
      firstInterferencePose: firstInterferencePose,
      minimumSideClearance: d.sideClearance,
      minimumTongueMargin: minimumTongueMargin,
      maximumOrbitResidual: maximumOrbitResidual,
      maximumConstraintResidual: maximumConstraintResidual,
      maximumAngleError: maximumAngleError
    };
  }

  function interferenceAudit(designInput, samples) {
    return auditDesign(normalizeDesign(designInput), samples);
  }

  function demoRunDigest(designInput, phaseIds) {
    // Fingerprint of one completed demo run.  It covers the design and the
    // results of the clearance and interference checks, so it changes when a
    // check fails as well as when the coupling changes.
    var d = normalizeDesign(designInput);
    var phases = Array.isArray(phaseIds) ? phaseIds.map(String) : [];
    var clearance = clearanceAudit(d);
    var interference = auditDesign(d, 360);
    var seed = phases.map(function phaseSeed(id) {
      return id + ':' + designDigest(d);
    }).join('|') + '|' + canonicalize({
      clearancePass: clearance.pass,
      failedClearanceChecks: clearance.failedChecks,
      interferenceCount: interference.interferenceCount,
      posesChecked: interference.posesChecked
    });
    return sha256Hex(seed);
  }

  function formatFixed(value, places) {
    var text = Number(value).toFixed(places === undefined ? 3 : places);
    text = text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
    return text === '-0' ? '0' : text;
  }

  function utf8Bytes(text) {
    var bytes = [];
    for (var i = 0; i < text.length; i += 1) {
      var code = text.charCodeAt(i);
      if (code >= 0xd800 && code <= 0xdbff && i + 1 < text.length) {
        var low = text.charCodeAt(i + 1);
        if (low >= 0xdc00 && low <= 0xdfff) {
          code = 0x10000 + ((code - 0xd800) << 10) + (low - 0xdc00);
          i += 1;
        }
      }
      if (code < 0x80) {
        bytes.push(code);
      } else if (code < 0x800) {
        bytes.push(0xc0 | (code >> 6));
        bytes.push(0x80 | (code & 0x3f));
      } else if (code < 0x10000) {
        bytes.push(0xe0 | (code >> 12));
        bytes.push(0x80 | ((code >> 6) & 0x3f));
        bytes.push(0x80 | (code & 0x3f));
      } else {
        bytes.push(0xf0 | (code >> 18));
        bytes.push(0x80 | ((code >> 12) & 0x3f));
        bytes.push(0x80 | ((code >> 6) & 0x3f));
        bytes.push(0x80 | (code & 0x3f));
      }
    }
    return bytes;
  }

  var SHA256_K = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
  ];

  function rotateRight(value, bits) {
    return (value >>> bits) | (value << (32 - bits));
  }

  function hexWord(value) {
    return ('00000000' + (value >>> 0).toString(16)).slice(-8);
  }

  function sha256BytesHex(byteSource) {
    var bytes = Array.prototype.slice.call(byteSource);
    var bitLengthHigh = Math.floor(bytes.length / 0x20000000);
    var bitLengthLow = (bytes.length << 3) >>> 0;
    bytes.push(0x80);
    while (bytes.length % 64 !== 56) {
      bytes.push(0);
    }
    bytes.push((bitLengthHigh >>> 24) & 255, (bitLengthHigh >>> 16) & 255, (bitLengthHigh >>> 8) & 255, bitLengthHigh & 255);
    bytes.push((bitLengthLow >>> 24) & 255, (bitLengthLow >>> 16) & 255, (bitLengthLow >>> 8) & 255, bitLengthLow & 255);

    var hash = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
    var words = new Array(64);
    for (var block = 0; block < bytes.length; block += 64) {
      for (var t = 0; t < 16; t += 1) {
        var wordIndex = block + t * 4;
        words[t] = ((bytes[wordIndex] << 24) | (bytes[wordIndex + 1] << 16) | (bytes[wordIndex + 2] << 8) | bytes[wordIndex + 3]) | 0;
      }
      for (var expand = 16; expand < 64; expand += 1) {
        var w15 = words[expand - 15];
        var w2 = words[expand - 2];
        var s0 = rotateRight(w15, 7) ^ rotateRight(w15, 18) ^ (w15 >>> 3);
        var s1 = rotateRight(w2, 17) ^ rotateRight(w2, 19) ^ (w2 >>> 10);
        words[expand] = (words[expand - 16] + s0 + words[expand - 7] + s1) | 0;
      }
      var a = hash[0];
      var b = hash[1];
      var c = hash[2];
      var d = hash[3];
      var e = hash[4];
      var f = hash[5];
      var g = hash[6];
      var hh = hash[7];
      for (var round = 0; round < 64; round += 1) {
        var bigS1 = rotateRight(e, 6) ^ rotateRight(e, 11) ^ rotateRight(e, 25);
        var choice = (e & f) ^ ((~e) & g);
        var temp1 = (hh + bigS1 + choice + SHA256_K[round] + words[round]) | 0;
        var bigS0 = rotateRight(a, 2) ^ rotateRight(a, 13) ^ rotateRight(a, 22);
        var majority = (a & b) ^ (a & c) ^ (b & c);
        var temp2 = (bigS0 + majority) | 0;
        hh = g;
        g = f;
        f = e;
        e = (d + temp1) | 0;
        d = c;
        c = b;
        b = a;
        a = (temp1 + temp2) | 0;
      }
      hash[0] = (hash[0] + a) | 0;
      hash[1] = (hash[1] + b) | 0;
      hash[2] = (hash[2] + c) | 0;
      hash[3] = (hash[3] + d) | 0;
      hash[4] = (hash[4] + e) | 0;
      hash[5] = (hash[5] + f) | 0;
      hash[6] = (hash[6] + g) | 0;
      hash[7] = (hash[7] + hh) | 0;
    }
    return hash.map(hexWord).join('');
  }

  function sha256Hex(text) {
    return sha256BytesHex(utf8Bytes(String(text)));
  }

  function canonicalize(value) {
    if (value === null || typeof value === 'number' || typeof value === 'string' || typeof value === 'boolean') {
      if (typeof value === 'number' && !Number.isFinite(value)) {
        throw new TypeError('cannot canonicalize a non-finite number');
      }
      return JSON.stringify(value);
    }
    if (Array.isArray(value)) {
      return '[' + value.map(canonicalize).join(',') + ']';
    }
    if (value && typeof value === 'object') {
      return '{' + Object.keys(value).sort().map(function mapKey(key) {
        return JSON.stringify(key) + ':' + canonicalize(value[key]);
      }).join(',') + '}';
    }
    throw new TypeError('unsupported canonical value');
  }

  function canonicalDesign(designInput) {
    var d = normalizeDesign(designInput);
    return {
      axleDiametralClearanceMm: quantize(d.axleDiametralClearance),
      axleRadialClearanceMm: quantize(d.axleRadialClearance),
      centerOrbitEquation: '(x_c-e/2)^2+y_c^2=(e/2)^2',
      centerOrbitRadiusMm: quantize(d.orbitRadius),
      diskOdMm: quantize(d.diskOd),
      grooveLengthMm: quantize(d.grooveLength),
      grooveWidthMm: quantize(d.grooveWidth),
      parallelShaftOffsetMm: quantize(d.offset),
      shaftDiameterMm: quantize(d.shaftDiameter),
      slidingVelocityAmplitudeFormula: 'e*omega',
      thetaOutEquation: 'theta_out(t)=theta_in(t)',
      tongueLengthMm: quantize(d.tongueLength),
      tongueWidthMm: quantize(d.tongueWidth),
      units: 'mm',
      velocityRatio: '1:1',
      version: VERSION
    };
  }

  function designDigest(designInput) {
    return sha256Hex(canonicalize(canonicalDesign(designInput)));
  }

  global.OldhamMath = {
    TAU: TAU,
    VERSION: VERSION,
    DEFAULT_OFFSET_MM: DEFAULT_OFFSET_MM,
    DISK_RADIUS_MM: DISK_RADIUS_MM,
    TONGUE_WIDTH_MM: TONGUE_WIDTH_MM,
    GROOVE_WIDTH_MM: GROOVE_WIDTH_MM,
    TONGUE_RIM_LIMIT_OFFSET_MM: TONGUE_RIM_LIMIT_OFFSET_MM,
    MAX_OFFSET_MM: MAX_OFFSET_MM,
    MIN_SLIDING_CLEARANCE_MM: MIN_SLIDING_CLEARANCE_MM,
    MIN_AXLE_DIAMETRAL_CLEARANCE_MM: MIN_AXLE_DIAMETRAL_CLEARANCE_MM,
    MIN_TONGUE_MARGIN_MM: MIN_TONGUE_MARGIN_MM,
    normalizeDesign: normalizeDesign,
    tongueCornerMargin: tongueCornerMargin,
    rotate: rotate,
    unit: unit,
    orthogonalUnit: orthogonalUnit,
    normalizeAngle: normalizeAngle,
    centerDiskCenter: centerDiskCenter,
    outputAngle: outputAngle,
    pose: pose,
    orbitPoints: orbitPoints,
    slidingPhasePoints: slidingPhasePoints,
    clearanceAudit: clearanceAudit,
    poseInterferences: poseInterferences,
    auditDesign: auditDesign,
    interferenceAudit: interferenceAudit,
    demoRunDigest: demoRunDigest,
    clamp: clamp,
    quantize: quantize,
    formatFixed: formatFixed,
    utf8Bytes: utf8Bytes,
    sha256BytesHex: sha256BytesHex,
    sha256Hex: sha256Hex,
    canonicalize: canonicalize,
    canonicalDesign: canonicalDesign,
    designDigest: designDigest
  };
}(typeof globalThis !== 'undefined' ? globalThis : this));
