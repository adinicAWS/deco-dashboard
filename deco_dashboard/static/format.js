// Formats a rate given in bytes per second as a bit rate (decimal units).
// Kept in its own file with no DOM access so it can be tested on its own.
function formatRate(bytesPerSec) {
  if (typeof bytesPerSec !== "number" || !isFinite(bytesPerSec) || bytesPerSec < 0) {
    return "\u2013";
  }
  var bits = bytesPerSec * 8;
  var units = [
    [1e9, "Gbit/s"],
    [1e6, "Mbit/s"],
    [1e3, "kbit/s"],
  ];
  for (var i = 0; i < units.length; i++) {
    if (bits >= units[i][0]) {
      var v = bits / units[i][0];
      return v.toFixed(v < 10 ? 2 : v < 100 ? 1 : 0) + " " + units[i][1];
    }
  }
  return Math.round(bits) + " bit/s";
}

// Label for the Connection value from the API. Old-style JavaScript, shared by both pages.
function formatConnection(connection) {
  var labels = { wired: "Wired", wifi_2_4: "Wi-Fi 2.4 GHz", wifi_5: "Wi-Fi 5 GHz" };
  return Object.prototype.hasOwnProperty.call(labels, connection) ? labels[connection] : "\u2013";
}

// Second line of a card on narrow screens: rates, then connection and Deco unit when known.
function formatSummary(d) {
  var parts = ["\u2193 " + formatRate(d.down_bps) + "  \u2191 " + formatRate(d.up_bps)];
  var connection = formatConnection(d.connection);
  if (connection !== "\u2013") parts.push(connection);
  if (d.node) parts.push(d.node);
  return parts.join(" \u00b7 ");
}

// Data amounts in decimal units (1 MB = 1000 kB), for the usage history.
function formatBytes(bytes) {
  if (typeof bytes !== "number" || !isFinite(bytes) || bytes < 0) return "\u2013";
  var units = ["B", "kB", "MB", "GB", "TB"];
  var i = 0;
  var v = bytes;
  function text(value, index) {
    return index === 0 ? String(Math.round(value)) : value.toFixed(value < 10 ? 2 : value < 100 ? 1 : 0);
  }
  while (v >= 1000 && i < units.length - 1) {
    v /= 1000;
    i++;
  }
  var s = text(v, i);
  if (parseFloat(s) >= 1000 && i < units.length - 1) {
    v /= 1000;
    i++;
    s = text(v, i);
  }
  return s + " " + units[i];
}
