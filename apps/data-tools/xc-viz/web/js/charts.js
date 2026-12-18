// charts -- reusable chart builders for the browser (port of xcviz.charts).
//
// Keeping these beside views2d means every window draws through one code path:
// a screenshot is never a re-implementation, it is the app's own output. The
// series chart keeps the desktop conventions exactly: min-max envelope first
// (so the band reads before the curves), max/mean/min/std/rms with markers,
// and the min/max curves BLACK in every view like the call-out markers.

import { fmtG } from "./fmt.js";

const FONT_PX = 11;
const ENVELOPE_COLOR = "rgba(209,209,209,0.6)";   // matplotlib '0.82' @ alpha .6
const CURVE_ORDER = ["max", "mean", "min", "std", "rms"];

/** Chart per-iteration statistics versus iteration onto a canvas. */
export function drawSeriesChart(canvas, table, opts) {
    const pal = opts.pal;
    const ctx = canvas.getContext("2d");
    const W = canvas.clientWidth || 640, H = canvas.clientHeight || 380;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const iters = table.iterations;
    if (!iters || !iters.length) { _notice(ctx, W, H, "-- no data --", pal); return; }

    // value range over all plotted metrics (envelope included)
    let lo = Infinity, hi = -Infinity;
    for (const m of CURVE_ORDER) {
        for (const v of table.metrics[m]) {
            if (v === null || !Number.isFinite(v)) continue;
            if (v < lo) lo = v;
            if (v > hi) hi = v;
        }
    }
    if (!Number.isFinite(lo)) { _notice(ctx, W, H, "-- no data --", pal); return; }
    if (lo === hi) { lo -= 0.5; hi += 0.5; }

    const m = { l: 62, r: 14, t: opts.title ? 34 : 14, b: 42 };
    const pw = W - m.l - m.r, ph = H - m.t - m.b;
    const xOf = (i) => m.l + (iters.length === 1 ? pw / 2 : pw * i / (iters.length - 1));
    const yOf = (v) => m.t + ph - ph * ((v - lo) / (hi - lo));

    ctx.font = `${FONT_PX}px system-ui, sans-serif`;
    if (opts.title) _title(ctx, pal.fg, opts.title, W);

    // grid + axes
    ctx.strokeStyle = pal.grid;
    ctx.globalAlpha = 0.3;
    const yTicks = niceTicks(lo, hi, 5);
    for (const v of yTicks) {
        ctx.beginPath(); ctx.moveTo(m.l, yOf(v)); ctx.lineTo(m.l + pw, yOf(v)); ctx.stroke();
    }
    ctx.globalAlpha = 1.0;
    ctx.strokeStyle = pal.grid;
    ctx.strokeRect(m.l, m.t, pw, ph);

    // min-max envelope first (fill_between parity)
    const mins = table.metrics.min, maxs = table.metrics.max;
    ctx.fillStyle = ENVELOPE_COLOR;
    ctx.beginPath();
    let started = false;
    for (let i = 0; i < iters.length; i += 1) {
        if (maxs[i] === null || mins[i] === null) continue;
        const x = xOf(i);
        if (!started) { ctx.moveTo(x, yOf(maxs[i])); started = true; }
        else ctx.lineTo(x, yOf(maxs[i]));
    }
    for (let i = iters.length - 1; i >= 0; i -= 1) {
        if (maxs[i] === null || mins[i] === null) continue;
        ctx.lineTo(xOf(i), yOf(mins[i]));
    }
    if (started) ctx.closePath(), ctx.fill();

    // metric curves with circle markers; min/max stay black
    const legend = [];
    for (const metric of CURVE_ORDER) {
        const vals = table.metrics[metric];
        const color = (metric === "min" || metric === "max") ? pal.marker : curveColor(metric, pal);
        ctx.strokeStyle = color;
        ctx.fillStyle = color;
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        let pen = false;
        for (let i = 0; i < iters.length; i += 1) {
            const v = vals[i];
            if (v === null || !Number.isFinite(v)) { pen = false; continue; }   // gap at missing frames
            const x = xOf(i), y = yOf(v);
            if (!pen) { ctx.moveTo(x, y); pen = true; } else ctx.lineTo(x, y);
        }
        ctx.stroke();
        for (let i = 0; i < iters.length; i += 1) {
            const v = vals[i];
            if (v === null || !Number.isFinite(v)) continue;
            ctx.beginPath();
            ctx.arc(xOf(i), yOf(v), 2.4, 0, 2 * Math.PI);
            ctx.fill();
        }
        legend.push([metric, color]);
    }

    // tick labels + axis titles
    ctx.fillStyle = pal.fg;
    ctx.textAlign = "right";
    for (const v of yTicks) ctx.fillText(fmtG(v), m.l - 6, yOf(v) + 4);
    ctx.textAlign = "center";
    const step = Math.max(1, Math.ceil(iters.length / 8));
    for (let i = 0; i < iters.length; i += step) ctx.fillText(String(iters[i]), xOf(i), m.t + ph + 16);
    ctx.fillText("iteration", m.l + pw / 2, H - 8);
    ctx.save();
    ctx.translate(14, m.t + ph / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.textAlign = "center";
    ctx.fillText(opts.ylabel || "statistic", 0, 0);
    ctx.restore();

    _legend(ctx, pal, legend, m.l + pw, m.t);
}

/** Numeric table beside the chart (desktop window parity: iter + metrics).
 *  `metrics` comes from env (xcviz.stats.METRICS served by the backend) so
 *  column order is never duplicated client-side. */
export function seriesTableHtml(table, metrics) {
    const cols = metrics && metrics.length ? metrics : Object.keys(table.metrics);
    let html = "<table class='series-table'><thead><tr><th>iter</th>";
    for (const c of cols) html += `<th>${c}</th>`;
    html += "</tr></thead><tbody>";
    table.iterations.forEach((it, i) => {
        html += `<tr><td>${it}</td>`;
        for (const c of cols) {
            const v = table.metrics[c] ? table.metrics[c][i] : null;
            html += `<td>${v === null || v === undefined ? "" : fmtG(v, 3)}</td>`;
        }
        html += "</tr>";
    });
    return html + "</tbody></table>";
}

/** System info panel: parsed Messages::System metadata as monospace text.
 *  Line structure mirrors xcviz.charts.draw_system_info exactly. */
export function systemInfoHtml(summary) {
    if (!summary) return "<pre class='sysinfo'>no system metadata (geometry-only session)</pre>";
    const lines = ["SYSTEM SETUP  (Messages::System from *.xcs)", ""];
    for (const key of ["name", "owner", "comments"]) {
        if (summary[key]) lines.push(`${key.padStart(10)} : ${summary[key]}`);
    }
    const refs = summary.referenced_files || [];
    if (refs.length) lines.push(`${"geometry".padStart(10)} : ${refs.join(", ")}`);

    const models = summary.models || [];
    if (models.length) {
        lines.push("", "MODELS");
        for (const mo of models) {
            lines.push(`  ${mo.name}`);
            if (mo.dofs && mo.dofs.length) lines.push(`      dofs       : ${mo.dofs.join(", ")}`);
            if (mo.algorithms && mo.algorithms.length) {
                lines.push(`      algorithms : ${mo.algorithms.join(", ")}`);
            }
        }
    }

    const consts = summary.physical_constants || [];
    if (consts.length) {
        lines.push("", "PHYSICAL CONSTANTS  (Record64)");
        for (const c of consts) {
            const vals = (c.values || []).map((v) => fmtG(v)).join(", ");
            lines.push(`  ${String(c.name).padEnd(10)} : ${vals}${c.units ? ` [${c.units}]` : ""}`);
        }
    }

    const notes = summary.notes || [];
    if (notes.length) {
        lines.push("", "NOTES");
        for (const n of notes) lines.push(`  ${n}`);
    }
    return `<pre class='sysinfo'>${escapeHtml(lines.join("\n"))}</pre>`;
}

// -- helpers ------------------------------------------------------------------ //

function curveColor(metric, pal) {
    // distinct hues on both themes; the desktop chart let matplotlib cycle,
    // these keep mean/std/rms readable against the black min/max pair
    return { mean: "#0072b2", std: "#e69f00", rms: "#009e73" }[metric] || pal.fg;
}

function niceTicks(lo, hi, target) {
    const span = hi - lo || 1;
    const raw = span / Math.max(target, 1);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const norm = raw / mag;
    const step = (norm >= 5 ? 10 : norm >= 2 ? 5 : norm >= 1 ? 2 : 1) * mag;
    const ticks = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-12; v += step) ticks.push(v);
    return ticks;
}

function _title(ctx, fg, title, W) {
    ctx.fillStyle = fg;
    ctx.textAlign = "center";
    let t = title;
    while (ctx.measureText(t).width > W - 16 && t.length > 8) t = t.slice(0, -2);
    ctx.fillText(t === title ? title : `${t}…`, W / 2, 18);
}

function _legend(ctx, pal, entries, rightX, topY) {
    const lineH = FONT_PX + 5;
    const wBox = Math.max(...entries.map(([t]) => ctx.measureText(t).width)) + 30;
    const hBox = entries.length * lineH + 8;
    const x = rightX - wBox - 6, y = topY + 6;
    ctx.save();
    ctx.fillStyle = pal.panel;
    ctx.strokeStyle = pal.grid;
    ctx.lineWidth = 1;
    ctx.fillRect(x, y, wBox, hBox);
    ctx.strokeRect(x, y, wBox, hBox);
    entries.forEach(([text, color], i) => {
        const yy = y + 6 + (i + 0.5) * lineH;
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.moveTo(x + 6, yy); ctx.lineTo(x + 20, yy); ctx.stroke();
        ctx.fillStyle = pal.fg;
        ctx.textAlign = "left";
        ctx.fillText(text, x + 24, yy + 4);
    });
    ctx.restore();
}

function _notice(ctx, W, H, text, pal) {
    ctx.fillStyle = pal.fg;
    ctx.textAlign = "center";
    ctx.font = `${FONT_PX + 1}px system-ui, sans-serif`;
    ctx.fillText(text, W / 2, H / 2);
}

function escapeHtml(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
