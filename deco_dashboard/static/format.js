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
