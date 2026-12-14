/**
 * Custom crisp SVG charts matching Attune Figma Mini Insights (05) & PPTX Slide 10 Fatigue Profile.
 */

export function renderMiniSparklineSVG(points, metric = "fatigue") {
  const W = 320;
  const H = 116;
  const padX = 16;
  const padY = 16;

  const valid = (points || [])
    .map((p, idx) => {
      const val = metric === "focus" ? p.attention_positive_focus : p.mental_fatigue_vas;
      return val !== null && val !== undefined ? { idx, val: Number(val), raw: p } : null;
    })
    .filter(Boolean);

  if (valid.length === 0) {
    return `
      <svg viewBox="0 0 ${W} ${H}" width="100%" height="116" role="img" aria-label="Trend chart empty">
        <line x1="${padX}" y1="${H - 22}" x2="${W - padX}" y2="${H - 22}" stroke="#E5E9F0" stroke-dasharray="4 4"/>
        <text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="#8A94A6" font-size="12" font-weight="600">
          Complete check-ins to see your trend
        </text>
      </svg>
    `;
  }

  const maxY = metric === "focus" ? 6 : 100;
  const minY = metric === "focus" ? 1 : 0;
  const plotW = W - padX * 2;
  const plotH = H - padY * 2;

  const coords = valid.map((d, i) => {
    const x = valid.length === 1 ? W / 2 : padX + (i / (valid.length - 1)) * plotW;
    const norm = (d.val - minY) / Math.max(1, maxY - minY);
    const y = padY + (1 - norm) * plotH;
    return { x, y, ...d };
  });

  const linePath = coords.map((c, i) => `${i === 0 ? "M" : "L"} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(" ");
  const areaPath =
    coords.length > 1
      ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(H - 8).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(H - 8).toFixed(1)} Z`
      : "";

  const dots = coords
    .map((c) => {
      const tip =
        metric === "focus"
          ? `Focus ${c.val}/6 (Q1 raw ${c.raw.attention_raw}) · ${c.raw.elapsed_min}m`
          : `Fatigue ${c.val}/100 · ${c.raw.elapsed_min}m`;
      return `
        <g class="spark-node">
          <circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="4.6" fill="#1249FF" stroke="#FFFFFF" stroke-width="1.8">
            <title>${tip}</title>
          </circle>
        </g>`;
    })
    .join("");

  return `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="116" role="img" aria-label="Trend sparkline">
      <defs>
        <linearGradient id="attuneAreaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#1249FF" stop-opacity="0.16"/>
          <stop offset="100%" stop-color="#1249FF" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      ${areaPath ? `<path d="${areaPath}" fill="url(#attuneAreaGrad)"/>` : ""}
      ${coords.length > 1 ? `<path d="${linePath}" fill="none" stroke="#1249FF" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>` : ""}
      ${dots}
    </svg>
  `;
}

export function renderFatigueProfileScatterSVG(observations, metric = "fatigue", compact = false) {
  const W = compact ? 250 : 680;
  const H = compact ? 150 : 262;
  const mL = compact ? 30 : 46;
  const mR = compact ? 12 : 20;
  const mT = compact ? 14 : 18;
  const mB = compact ? 26 : 46;
  const plotW = W - mL - mR;
  const plotH = H - mT - mB;

  const isFocus = metric === "focus";
  const isPerclos = metric === "perclos";
  const yMin = isFocus ? 1 : 0;
  const yMax = isFocus ? 6 : isPerclos ? 35 : 100;
  const yTicks = isFocus ? [1, 2, 3, 4, 5, 6] : isPerclos ? [0, 10, 20, 30] : [0, 25, 50, 75, 100];
  const xMax = 125;
  const xTicks = [0, 30, 60, 90, 120];

  const sx = (min) => mL + (Math.min(xMax, Math.max(0, min)) / xMax) * plotW;
  const sy = (val) => mT + (1 - (Math.min(yMax, Math.max(yMin, val)) - yMin) / (yMax - yMin)) * plotH;

  // Pilot windows shaded softly (0-25, 50-75, 95-120 min)
  const bands = [
    [0, 25],
    [50, 75],
    [95, 120],
  ]
    .map(
      ([a, b]) =>
        `<rect x="${sx(a).toFixed(1)}" y="${mT}" width="${(sx(b) - sx(a)).toFixed(1)}" height="${plotH}" fill="#1249FF" fill-opacity="0.045"/>`
    )
    .join("");

  const gridY = yTicks
    .map((t) => {
      const y = sy(t).toFixed(1);
      return `
        <line x1="${mL}" y1="${y}" x2="${W - mR}" y2="${y}" stroke="#E5E9F0" stroke-width="1"/>
        <text x="${mL - 7}" y="${Number(y) + 3.5}" text-anchor="end" fill="#8A94A6" font-size="${compact ? 9 : 11}" font-weight="600">${t}</text>
      `;
    })
    .join("");

  const gridX = xTicks
    .map((t) => {
      const x = sx(t).toFixed(1);
      return `
        <text x="${x}" y="${H - (compact ? 7 : 24)}" text-anchor="middle" fill="#8A94A6" font-size="${compact ? 9 : 11}" font-weight="600">${t}</text>
      `;
    })
    .join("");

  const pts = (observations || [])
    .map((o) => {
      const val = isFocus ? o.attention_positive_focus : isPerclos ? o.pre_perclos_60s : o.mental_fatigue_vas;
      if (val === null || val === undefined) return null;
      return { ...o, yVal: Number(val) };
    })
    .filter(Boolean);

  // Subtle binned mean connecting trend line (without imposing a universal curve)
  let meanPath = "";
  if (!compact && pts.length >= 3) {
    const binRanges = [
      [0, 25],
      [25, 50],
      [50, 75],
      [75, 95],
      [95, 125],
    ];
    const binPts = [];
    for (const [a, b] of binRanges) {
      const inBin = pts.filter((p) => p.elapsed_min >= a && p.elapsed_min < b);
      if (inBin.length >= 2) {
        const avgX = inBin.reduce((s, p) => s + p.elapsed_min, 0) / inBin.length;
        const avgY = inBin.reduce((s, p) => s + p.yVal, 0) / inBin.length;
        binPts.push({ x: sx(avgX), y: sy(avgY) });
      }
    }
    if (binPts.length >= 2) {
      meanPath = `<path d="${binPts.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ")}" fill="none" stroke="#111827" stroke-opacity="0.35" stroke-width="2" stroke-dasharray="5 4"/>`;
    }
  }

  const circles = pts
    .map((p) => {
      const cx = sx(p.elapsed_min).toFixed(1);
      const cy = sy(p.yVal).toFixed(1);
      const r = compact ? 3.8 : 5.6;
      const tip = `${p.elapsed_min} min · ${isFocus ? `Focus ${p.yVal}/6` : isPerclos ? `PERCLOS ${p.yVal}%` : `Fatigue ${p.yVal}/100`} · ${p.activity} (${p.trigger_type})`;
      if (p.is_self_initiated) {
        return `<circle cx="${cx}" cy="${cy}" r="${r + 0.8}" fill="#FFFFFF" stroke="#1E293B" stroke-width="2.1"><title>${tip}</title></circle>`;
      }
      return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${p.activity_color || "#1249FF"}" fill-opacity="0.88" stroke="#FFFFFF" stroke-width="1.2"><title>${tip}</title></circle>`;
    })
    .join("");

  const emptyNote =
    pts.length === 0
      ? `<text x="${mL + plotW / 2}" y="${mT + plotH / 2}" text-anchor="middle" fill="#8A94A6" font-size="12" font-weight="600">No observations yet</text>`
      : "";

  const xAxisTitle = compact
    ? ""
    : `<text x="${mL + plotW / 2}" y="${H - 5}" text-anchor="middle" fill="#64748B" font-size="11.5" font-weight="600">Elapsed work time (min)</text>`;

  return `
    <svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Personal fatigue scatter plot">
      ${bands}
      ${gridY}
      <line x1="${mL}" y1="${mT}" x2="${mL}" y2="${H - mB}" stroke="#CBD5E1" stroke-width="1.2"/>
      <line x1="${mL}" y1="${H - mB}" x2="${W - mR}" y2="${H - mB}" stroke="#CBD5E1" stroke-width="1.2"/>
      ${gridX}
      ${xAxisTitle}
      ${meanPath}
      ${circles}
      ${emptyNote}
    </svg>
  `;
}

export function renderLiveEarTimelineSVG(samples, threshold) {
  const W = 640;
  const H = 128;
  const padL = 38;
  const padR = 14;
  const padT = 12;
  const padB = 20;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const yMin = 0.08;
  const yMax = 0.42;
  const sy = (v) => padT + (1 - (Math.min(yMax, Math.max(yMin, v)) - yMin) / (yMax - yMin)) * plotH;

  const threshY = threshold ? sy(threshold).toFixed(1) : null;
  const validPts = (samples || []).slice(-60);

  let segs = "";
  let currentPath = [];
  const flush = () => {
    if (currentPath.length >= 2) {
      segs += `<path d="${currentPath.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ")}" fill="none" stroke="#1249FF" stroke-width="2" stroke-linecap="round"/>`;
    }
    currentPath = [];
  };

  validPts.forEach((s, i) => {
    const x = padL + (i / Math.max(1, validPts.length - 1)) * plotW;
    if (s.is_valid && s.ear_avg !== null && s.ear_avg !== undefined) {
      currentPath.push({ x, y: sy(s.ear_avg) });
    } else {
      flush();
    }
  });
  flush();

  return `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="128" role="img" aria-label="Live EAR stream">
      <rect x="${padL}" y="${padT}" width="${plotW}" height="${plotH}" fill="#F8FAFC" rx="8"/>
      ${[0.15, 0.25, 0.35]
        .map((t) => {
          const y = sy(t).toFixed(1);
          return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#E5E9F0"/><text x="${padL - 6}" y="${Number(y) + 3}" text-anchor="end" fill="#8A94A6" font-size="10">${t.toFixed(2)}</text>`;
        })
        .join("")}
      ${threshY ? `<line x1="${padL}" y1="${threshY}" x2="${W - padR}" y2="${threshY}" stroke="#EF4444" stroke-dasharray="4 4" stroke-width="1.3"/><text x="${W - padR - 4}" y="${Number(threshY) - 4}" text-anchor="end" fill="#EF4444" font-size="10" font-weight="600">Closure thresh ${Number(threshold).toFixed(3)}</text>` : ""}
      ${segs || `<text x="${padL + plotW / 2}" y="${padT + plotH / 2}" text-anchor="middle" fill="#8A94A6" font-size="11.5">Waiting for live EAR samples…</text>`}
    </svg>
  `;
}
