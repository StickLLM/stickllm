// StickLLM app-agent bridge: long-polls the app-agent service and runs Presentation API JS in this editor.
(function (window) {
  // Service base = this page's URL minus /oo/plugin/..., so it also works behind a path prefix (gateway /appagent).
  var base = window.location.href.split("?")[0].replace(/\/oo\/plugin\/[^\/]*$/, ""), cid = Math.random().toString(36).slice(2), started = false;
  function docKey() {
    try {
      var q = new URLSearchParams(window.location.search || "");
      var k = q.get("doc") || q.get("key") || "";
      if (k) return k;
      if (window.Asc && Asc.plugin && Asc.plugin.info && Asc.plugin.info.documentKey) return String(Asc.plugin.info.documentKey);
    } catch (e) {}
    return "";
  }
  function post(id, value) {
    return fetch(base + "/oo/result", {method: "POST", headers: {"Content-Type": "application/json", "X-StickLLM-Client": "ui"},
      body: JSON.stringify({id: id, value: value})}).catch(function () {});
  }
  function run(job) {
    return new Promise(function (resolve) {
      var done = false, timer = setTimeout(function () { if (!done) { done = true; resolve(JSON.stringify({__error: "callCommand timeout"})); } }, 20000);
      var f;
      try { f = new Function(job.code); } catch (e) { done = true; clearTimeout(timer); return resolve(JSON.stringify({__error: "compile: " + e})); }
      window.Asc.plugin.callCommand(f, false, true, function (res) { if (!done) { done = true; clearTimeout(timer); resolve(res); } });
    });
  }
  function loop() {
    var dk = encodeURIComponent(docKey());
    fetch(base + "/oo/poll?client=" + cid + (dk ? ("&doc=" + dk) : ""), {headers: {"X-StickLLM-Client": "ui"}}).then(function (r) {
      if (r.status === 409) return r.json().then(function (j) { throw new Error((j && j.message) || "session_busy"); });
      return r.status === 200 ? r.json() : null;
    })
      .then(function (job) {
        if (!job) return loop();
        if (job.error === "session_busy") { setTimeout(loop, 2000); return; }
        run(job).then(function (res) { return post(job.id, res); }).then(loop);
      })
      .catch(function () { setTimeout(loop, 1000); });
  }
  window.Asc.plugin.init = function () { if (!started) { started = true; loop(); } };
  window.Asc.plugin.button = function () {};
})(window);
