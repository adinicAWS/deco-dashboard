(function () {
  var DEFAULT_INTERVAL_S = 5;
  var rows = document.getElementById("rows");
  var errorBox = document.getElementById("error");
  var updated = document.getElementById("updated");
  var MESSAGES = {
    unreachable: "Cannot reach the Deco.",
    auth_failed: "The Deco rejected the login. Check the credentials and restart the dashboard.",
    bad_response: "The Deco sent a response the dashboard could not read.",
    starting: "Starting up. Waiting for the first reading from the Deco.",
  };

  function cell(tr, text, cls, title) {
    var td = document.createElement("td");
    td.textContent = text; // textContent: device names are not trusted
    if (cls) td.className = cls;
    if (title) td.title = title;
    tr.appendChild(td);
  }

  function statTitle(s, key) {
    var m = s && s[key];
    return m ? "avg " + formatRate(m.avg) + ", min " + formatRate(m.min) + ", max " + formatRate(m.max) : "";
  }

  function render(devices) {
    var frag = document.createDocumentFragment();
    devices.forEach(function (d, i) {
      var tr = document.createElement("tr");
      var b = d.stats && d.stats.bandwidth_bps;
      cell(tr, String(i + 1));
      cell(tr, d.name, "name");
      cell(tr, d.mac, "mac c-mac");
      cell(tr, formatRate(d.down_bps), "num", statTitle(d.stats, "down_bps"));
      cell(tr, formatRate(d.up_bps), "num", statTitle(d.stats, "up_bps"));
      cell(tr, formatRate(d.bandwidth_bps), "num c-total");
      cell(tr, b ? formatRate(b.avg) : "\u2013", "num");
      cell(tr, b ? formatRate(b.min) : "\u2013", "num c-min");
      cell(tr, b ? formatRate(b.max) : "\u2013", "num c-max");
      frag.appendChild(tr);
    });
    while (rows.firstChild) rows.removeChild(rows.firstChild);
    rows.appendChild(frag);
  }

  function showError(text) {
    errorBox.textContent = text;
    errorBox.hidden = false;
  }

  function handle(body) {
    if (body.devices) {
      render(body.devices); // also when stale: keep the latest list we have
      updated.textContent = "Last update: " + new Date(body.updated_at).toLocaleTimeString();
    }
    if (body.error) {
      showError((MESSAGES[body.error] || "Error: " + body.error) + (body.devices ? " Showing the last good reading." : ""));
    } else {
      errorBox.hidden = true;
    }
  }

  // Plain XMLHttpRequest and ES5 so that old kiosk browsers on a Pi can run this.
  function refresh() {
    var next = DEFAULT_INTERVAL_S;
    var done = false;
    function finish() {
      if (done) return;
      done = true;
      setTimeout(refresh, next * 1000);
    }
    var xhr = new XMLHttpRequest();
    xhr.open("GET", "/api/top-devices?_=" + new Date().getTime());
    xhr.timeout = 15000;
    xhr.onload = function () {
      var body = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch (e) {
        showError("The backend sent a response the page could not read. Showing the last good reading.");
        return finish();
      }
      if (body.poll_interval_seconds > 0) next = body.poll_interval_seconds;
      try {
        handle(body);
      } catch (e) {
        showError("Display error: " + (e && e.message ? e.message : e));
      }
      finish();
    };
    xhr.onerror = xhr.ontimeout = function () {
      showError("Cannot reach the dashboard backend. Showing the last good reading.");
      finish();
    };
    xhr.send();
  }

  refresh();
})();
