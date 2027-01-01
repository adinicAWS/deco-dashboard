// Numbers and shapes for the usage chart, with no DOM access so they can be tested on their own.
// Old-style JavaScript, loaded as a classic script before usage.js.

// The smallest "round" number (1, 2, 5 times a power of ten) that is at least `value`.
function niceMax(value) {
  if (!(value > 0)) return 1;
  var exp = Math.pow(10, Math.floor(Math.log(value) / Math.LN10));
  var f = value / exp;
  var nice = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10;
  return nice * exp;
}

// Width in pixels that a y-axis label needs at 11px, with some room at each side.
function axisLabelWidth(text) {
  return Math.ceil(String(text).length * 6.4) + 12;
}

// points: the "points" array of /api/usage/series (one per minute). view: "data" (bytes per
// minute) or "speed" (average rate of each minute, with the highest total rate of that minute
// as a line). The download is stacked at the bottom and the upload on top.
function chartModel(points, view) {
  var bars = [];
  var top = 0;
  var anyData = false;
  for (var i = 0; i < points.length; i++) {
    var p = points[i];
    var down = 0, up = 0, peak = null;
    if (view === "data") {
      down = p.down_bytes;
      up = p.up_bytes;
    } else if (p.avg) {
      down = p.avg.down_bps;
      up = p.avg.up_bps;
      peak = p.max.total_bps;
    }
    var empty = !p.seconds;
    if (!empty) anyData = true;
    bars.push({ index: i, minute: p.minute, down: down, up: up, peak: peak, empty: empty });
    top = Math.max(top, down + up, peak || 0);
  }
  var yMax = niceMax(top);
  return { bars: bars, yMax: yMax, ticks: [0, yMax / 4, yMax / 2, (3 * yMax) / 4, yMax], empty: !anyData };
}

function num(n) {
  return n.toFixed(1);
}

// The three shapes of the chart as SVG path data: the download area, the upload area stacked on
// it, and the line of highest rates. Each point is a step one slot wide, and minutes with nothing
// counted are left blank (the shapes stop and start again), so a gap looks like a gap.
// geometry: left and top of the plot, its width and height, in pixels.
function chartPaths(model, geometry) {
  var bars = model.bars;
  var slot = geometry.width / Math.max(bars.length, 1);
  var bottom = geometry.top + geometry.height;
  function y(v) {
    return bottom - (v / model.yMax) * geometry.height;
  }
  function x(i) {
    return geometry.left + i * slot;
  }
  var downD = [], upD = [], peakD = [];
  var i = 0;
  while (i < bars.length) {
    if (bars[i].empty) {
      i++;
      continue;
    }
    var j = i;
    while (j + 1 < bars.length && !bars[j + 1].empty) j++; // the run i..j has data
    var k;
    var d = "M" + num(x(i)) + "," + num(bottom);
    for (k = i; k <= j; k++) d += "L" + num(x(k)) + "," + num(y(bars[k].down)) + "L" + num(x(k + 1)) + "," + num(y(bars[k].down));
    downD.push(d + "L" + num(x(j + 1)) + "," + num(bottom) + "Z");
    d = "M" + num(x(i)) + "," + num(y(bars[i].down));
    for (k = i; k <= j; k++) d += "L" + num(x(k)) + "," + num(y(bars[k].down + bars[k].up)) + "L" + num(x(k + 1)) + "," + num(y(bars[k].down + bars[k].up));
    for (k = j; k >= i; k--) d += "L" + num(x(k + 1)) + "," + num(y(bars[k].down)) + "L" + num(x(k)) + "," + num(y(bars[k].down));
    upD.push(d + "Z");
    if (bars[i].peak !== null) {
      d = "M" + num(x(i)) + "," + num(y(bars[i].peak));
      for (k = i; k <= j; k++) d += "L" + num(x(k)) + "," + num(y(bars[k].peak)) + "L" + num(x(k + 1)) + "," + num(y(bars[k].peak));
      peakD.push(d);
    }
    i = j + 1;
  }
  return { down: downD.join(""), up: upD.join(""), peak: peakD.join(""), slot: slot };
}

// Which point is under a pointer at x (in chart pixels)? -1 when it is outside the plot.
function pointerIndex(x, left, slot, count) {
  var i = Math.floor((x - left) / slot);
  return i >= 0 && i < count ? i : -1;
}

var DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
var MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function pad2(n) {
  return (n < 10 ? "0" : "") + n;
}

// Labels for the time axis, in the browser's time zone: on every 4th hour.
function xLabels(points) {
  var labels = [];
  for (var i = 0; i < points.length; i++) {
    var d = new Date(points[i].minute);
    if (d.getMinutes() === 0 && d.getHours() % 4 === 0) labels.push({ index: i, text: pad2(d.getHours()) + ":00" });
  }
  return labels;
}

// The line shown when a point is hovered or tapped. fmtBytes and fmtRate are passed in.
function describeMinute(p, fmtBytes, fmtRate) {
  var d = new Date(p.minute);
  var when = DAY_NAMES[d.getDay()] + " " + d.getDate() + " " + MONTH_NAMES[d.getMonth()] + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes());
  if (!p.seconds) return when + " \u00b7 no data";
  function rates(r) {
    return "\u2193 " + fmtRate(r.down_bps) + " \u2191 " + fmtRate(r.up_bps) + " (total " + fmtRate(r.total_bps) + ")";
  }
  return (
    when + " \u00b7 Data \u2193 " + fmtBytes(p.down_bytes) + " \u2191 " + fmtBytes(p.up_bytes) +
    " \u00b7 Avg " + rates(p.avg) + " \u00b7 Max " + rates(p.max) + " \u00b7 Min " + rates(p.min)
  );
}
