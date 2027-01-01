// Numbers for the usage chart, with no DOM access so they can be tested on their own.
// Old-style JavaScript, loaded as a classic script before usage.js.

// The smallest "round" number (1, 2, 5 times a power of ten) that is at least `value`.
function niceMax(value) {
  if (!(value > 0)) return 1;
  var exp = Math.pow(10, Math.floor(Math.log(value) / Math.LN10));
  var f = value / exp;
  var nice = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10;
  return nice * exp;
}

// points: the "points" array of /api/usage/series. view: "data" (bytes per hour) or
// "speed" (average rate per hour with a marker at the highest total rate of the hour).
// Bars stack the download on the bottom and the upload on top.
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
    bars.push({ index: i, hour: p.hour, down: down, up: up, peak: peak, empty: empty });
    top = Math.max(top, down + up, peak || 0);
  }
  var yMax = niceMax(top);
  return { bars: bars, yMax: yMax, ticks: [0, yMax / 4, yMax / 2, (3 * yMax) / 4, yMax], empty: !anyData };
}

// Width in pixels that a y-axis label needs at 11px, with some room at each side.
function axisLabelWidth(text) {
  return Math.ceil(String(text).length * 6.4) + 12;
}

var DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
var MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function pad2(n) {
  return (n < 10 ? "0" : "") + n;
}

// Where to put labels under the chart, in the browser's time zone:
// 24h every 4 hours, 7d at each midnight, 30d at midnight on every 5th day of the month.
function xLabels(points, range) {
  var labels = [];
  for (var i = 0; i < points.length; i++) {
    var d = new Date(points[i].hour);
    var text = null;
    if (range === "24h") {
      if (d.getHours() % 4 === 0) text = pad2(d.getHours()) + ":00";
    } else if (range === "7d") {
      if (d.getHours() === 0) text = DAY_NAMES[d.getDay()];
    } else if (d.getHours() === 0 && d.getDate() % 5 === 0) {
      text = d.getDate() + " " + MONTH_NAMES[d.getMonth()];
    }
    if (text) labels.push({ index: i, text: text });
  }
  return labels;
}

// The line shown when a bar is hovered or tapped. fmtBytes and fmtRate are passed in.
function describeHour(p, fmtBytes, fmtRate) {
  var d = new Date(p.hour);
  var when = DAY_NAMES[d.getDay()] + " " + d.getDate() + " " + MONTH_NAMES[d.getMonth()] + " " + pad2(d.getHours()) + ":00";
  if (!p.seconds) return when + " \u00b7 no data";
  function rates(r) {
    return "\u2193 " + fmtRate(r.down_bps) + " \u2191 " + fmtRate(r.up_bps) + " (total " + fmtRate(r.total_bps) + ")";
  }
  return (
    when + " \u00b7 Data \u2193 " + fmtBytes(p.down_bytes) + " \u2191 " + fmtBytes(p.up_bytes) +
    " \u00b7 Avg " + rates(p.avg) + " \u00b7 Max " + rates(p.max) + " \u00b7 Min " + rates(p.min)
  );
}
