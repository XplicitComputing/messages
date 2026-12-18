// fmt -- number formatting shared by readouts, call-outs and chart ticks.
//
// Mirrors Python's %g so browser-side labels match the desktop app's output
// exactly (statistics stay server-side in float64; only display is here).

/** %.6g: six significant digits, trailing zeros stripped, exponent padded. */
export function fmtG(v, sig = 6) {
    if (v === null || v === undefined || Number.isNaN(v)) return "--";
    if (!Number.isFinite(v)) return v > 0 ? "inf" : "-inf";
    let s = v.toPrecision(sig);
    if (s.indexOf("e") >= 0) {                    // normalize exponent to %g form
        const [mant, exp] = s.split("e");
        let e = parseInt(exp, 10);
        let m = mant.replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
        const sign = e < 0 ? "-" : "+";
        e = Math.abs(e);
        s = `${m}e${sign}${String(e).padStart(2, "0")}`;
    } else {
        s = s.replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
    }
    return s;
}

/** %g with a unit suffix, empty when the field carries no units literal. */
export function fmtUnits(v, units) {
    const t = fmtG(v);
    return units ? `${t} ${units}` : t;
}
