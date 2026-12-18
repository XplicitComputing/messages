// views2d -- the 2-D view's histogram panel (canvas 2D).
//
// Port of render2d.histogram: bars over finite values with mean/median markers,
// min/max reference lines staying BLACK in every view (theme.MARKER), and the
// same bar/marker colors so a chart reads identically to the desktop app. The
// projection itself is the WebGL scene under an orthographic snap camera; this
// module draws only the distribution beside it.

import { histogramCounts } from "./coloring.js";
import { fmtG } from "./fmt.js";

const BAR_COLOR = "#4477aa";        // render2d.histogram bar color
const MEAN_COLOR = "#cc3311";       // mean marker
const MEDIAN_COLOR = "#222222";     // median marker
const FONT_PX = 11;                 // compact chart typography (dense-field convention)

/** Draw the histogram of `scalars` into a canvas, themed by `pal`.
 *  `bins` comes from env (xcviz.api.HISTOGRAM_BINS served via /api/env). */
export function drawHistogram(canvas, scalars, units, pal, title, bins = 48) {
    const ctx = canvas.getContext("2d");
    const W = canvas.clientWidth || 360, H = canvas.clientHeight || 300;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const { counts, lo, hi } = histogramCounts(scalars, bins);
    const total = counts.reduce((a, b) => a + b, 0);
    if (!total) { _centered(ctx, W, H, "-- no data --", pal); return; }

    // plot frame with margins for labels/legend
    const m = { l: 46, r: 10, t: title ? 30 : 12, b: 40 };
    const pw = W - m.l - m.r, ph = H - m.t - m.b;
    const maxCount = Math.max(...counts);

    ctx.font = `${FONT_PX}px system-ui, sans-serif`;
    if (title) { _fitTitle(ctx, pal.fg, title, W); }

    // bars
    const bw = pw / counts.length;
    ctx.fillStyle = BAR_COLOR;
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 0.3;
    for (let i = 0; i < counts.length; i += 1) {
        if (!counts[i]) continue;
        const h = (counts[i] / maxCount) * ph;
        ctx.fillRect(m.l + i * bw, m.t + ph - h, Math.max(bw - 0.5, 0.5), h);
        ctx.strokeRect(m.l + i * bw, m.t + ph - h, Math.max(bw - 0.5, 0.5), h);
    }

    // axes frame + ticks
    ctx.strokeStyle = pal.grid;
    ctx.lineWidth = 1;
    ctx.strokeRect(m.l, m.t, pw, ph);
    ctx.fillStyle = pal.fg;
    for (let k = 0; k <= 4; k += 1) {                     // x ticks: value [units]
        const v = lo + (hi - lo) * (k / 4);
        const x = m.l + pw * (k / 4);
        ctx.textAlign = "center";
        ctx.fillText(fmtG(v), x, m.t + ph + 14);
    }
    for (let k = 0; k <= 3; k += 1) {                     // y ticks: count
        const c = Math.round((maxCount * k) / 3);
        const y = m.t + ph - (ph * k) / 3;
        ctx.textAlign = "right";
        ctx.fillText(String(c), m.l - 6, y + 4);
    }
    _axisLabels(ctx, W, H, `value${units ? ` [${units}]` : ""}`, "count", pal);

    // mean/median markers over the finite values (same selection as the bars)
    const fin = [];
    for (let i = 0; i < scalars.length; i += 1) if (Number.isFinite(scalars[i])) fin.push(scalars[i]);
    fin.sort((a, b) => a - b);
    const mean = fin.reduce((a, b) => a + b, 0) / fin.length;
    const median = fin.length % 2 ? fin[(fin.length - 1) / 2]
                                  : (fin[fin.length / 2 - 1] + fin[fin.length / 2]) / 2;
    const xOf = (v) => m.l + pw * ((v - lo) / ((hi - lo) || 1));
    // reference lines span the plot frame; min/max stay black in every view
    _vline(ctx, xOf(lo), m.t, m.t + ph, pal.marker, []);        // solid
    _vline(ctx, xOf(hi), m.t, m.t + ph, pal.marker, [4, 3]);    // dashed
    _vline(ctx, xOf(mean), m.t, m.t + ph, MEAN_COLOR, [5, 3]);
    _vline(ctx, xOf(median), m.t, m.t + ph, MEDIAN_COLOR, [1.5, 2.5]);

    // legend (matplotlib loc="best" stand-in: top-right inside the frame)
    _legend(ctx, pal, [
        [`min ${fmtG(lo)}`, pal.marker, []],
        [`max ${fmtG(hi)}`, pal.marker, [4, 3]],
        [`mean ${fmtG(mean)}`, MEAN_COLOR, [5, 3]],
        [`median ${fmtG(median)}`, MEDIAN_COLOR, [1.5, 2.5]],
    ], m.l + pw, m.t);
}

function _vline(ctx, x, yTop, yBottom, color, dash) {
    ctx.save();
    ctx.strokeStyle = color;
    ctx.setLineDash(dash);
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(x, yTop);
    ctx.lineTo(x, yBottom);
    ctx.stroke();
    ctx.restore();
}

function _legend(ctx, pal, entries, rightX, topY) {
    const lineH = FONT_PX + 5;
    const wBox = Math.max(...entries.map(([t]) => ctx.measureText(t).width)) + 34;
    const hBox = entries.length * lineH + 8;
    let x = rightX - wBox - 6, y = topY + 6;
    ctx.save();
    ctx.fillStyle = pal.panel;
    ctx.strokeStyle = pal.grid;
    ctx.lineWidth = 1;
    ctx.fillRect(x, y, wBox, hBox);
    ctx.strokeRect(x, y, wBox, hBox);
    ctx.font = `${FONT_PX}px system-ui, sans-serif`;
    entries.forEach(([text, color, dash], i) => {
        const yy = y + 6 + (i + 0.5) * lineH;
        ctx.strokeStyle = color;                     // dashed swatch segment
        ctx.setLineDash(dash);
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(x + 6, yy);
        ctx.lineTo(x + 24, yy);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = pal.fg;
        ctx.textAlign = "left";
        ctx.fillText(text, x + 28, yy + 4);
    });
    ctx.restore();
}

function _axisLabels(ctx, W, H, xlabel, ylabel, pal) {
    ctx.fillStyle = pal.fg;
    ctx.textAlign = "center";
    ctx.fillText(xlabel, W / 2, H - 6);
    ctx.save();
    ctx.translate(12, H / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(ylabel, 0, 0);
    ctx.restore();
}

function _fitTitle(ctx, fg, title, W) {
    ctx.fillStyle = fg;
    ctx.textAlign = "center";
    let t = title;
    while (ctx.measureText(t).width > W - 12 && t.length > 8) t = t.slice(0, -2);
    ctx.fillText(t === title ? title : `${t}…`, W / 2, 16);
}

function _centered(ctx, W, H, text, pal) {
    ctx.fillStyle = pal.fg;
    ctx.textAlign = "center";
    ctx.font = `${FONT_PX + 1}px system-ui, sans-serif`;
    ctx.fillText(text, W / 2, H / 2);
}

/** Projection-plane corner labels for the overlay canvas (axis-label parity:
 *  SI meters on both retained axes). */
export function drawProjectionLabels(ctx, planeLabelPair, w, h, color) {
    ctx.save();
    ctx.fillStyle = color;
    ctx.font = `${FONT_PX}px system-ui, sans-serif`;
    ctx.textAlign = "center";
    ctx.fillText(planeLabelPair[0], w / 2, h - 6);          // horizontal axis label
    ctx.translate(14, h / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(planeLabelPair[1], 0, 0);                  // vertical axis label
    ctx.restore();
}
