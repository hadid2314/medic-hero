// Visitor counting for every page of the site. No cookies and nothing saved in the browser:
// the visit number below lives only until the tab is closed or reloaded.
(function () {
  var U = "https://eilldlbssclhcooapxmt.supabase.co/rest/v1/";
  var K = "sb_publishable_tViO-C9zdgKKgljn9vRkQg_TR3ZVqLQ";
  var sid = (Date.now().toString(36) + Math.random().toString(36).slice(2, 10)).slice(0, 20);
  var seen = false, legacy = false;

  var q = new URLSearchParams(location.search);
  var clean = function (s, n) { return String(s || "").toLowerCase().replace(/[^a-z0-9 ._-]/g, "").slice(0, n); };
  // Links you share can say where they were posted: shumiile.com/?from=instagram or ?utm_source=instagram&utm_campaign=finals
  var src = clean(q.get("utm_source") || q.get("from") || q.get("ref"), 40);
  var campaign = clean(q.get("utm_campaign"), 40);
  var ref = "";
  try { var r = document.referrer && new URL(document.referrer).hostname; if (r && r !== location.hostname) ref = r.replace(/^www\./, "").slice(0, 60); } catch (e) {}
  var tz = "";
  try { tz = (Intl.DateTimeFormat().resolvedOptions().timeZone || "").slice(0, 40); } catch (e) {}
  var device = function () { return innerWidth < 700 ? "mobile" : "desktop"; };
  var here = "home";

  function send(table, row) {
    return fetch(U + table, {
      method: "POST", keepalive: true,
      headers: { apikey: K, Authorization: "Bearer " + K, "Content-Type": "application/json", Prefer: "return=minimal" },
      body: JSON.stringify(row)
    }).catch(function () { return { ok: false, status: 0 }; });
  }

  function view(path) {
    here = String(path || "home").slice(0, 70);
    var old = { path: here };
    var row = { path: here, entry: !seen, ref: seen ? "" : ref, device: device(), sid: sid, src: src, campaign: campaign, tz: tz };
    seen = true;
    if (legacy) return send("views", old);
    // Until supabase/analytics.sql has been run the table only takes the page name, so fall back to that.
    send("views", row).then(function (res) { if (res.status >= 400 && res.status < 500) { legacy = true; send("views", old); } });
  }

  function click(kind, label, target) {
    send("clicks", { sid: sid, kind: clean(kind, 20), label: String(label || "").replace(/\s+/g, " ").trim().slice(0, 80),
      target: String(target || "").slice(0, 120), path: here, ref: ref, src: src, device: device() });
  }

  function onClick(e) {
    if (e.type === "auxclick" && e.button !== 1) return;
    var a = e.target && e.target.closest && e.target.closest("a[href]");
    if (!a) return;
    var href = a.getAttribute("href") || "", host = "";
    try { host = new URL(a.href).hostname.replace(/^www\./, ""); } catch (err) {}
    var kind = /(^|\.)payhip\.com$/.test(host) ? "buy"
      : /(^|\.)(youtube\.com|youtu\.be)$/.test(host) ? "video"
      : /^mailto:/i.test(href) ? "email"
      : /^(anki|ukmla-mnemonics)\.html/.test(href) ? "product-page"
      : host && host !== location.hostname ? "out" : "";
    if (!kind) return;
    var label = a.dataset.t || (a.querySelector("strong,b,h3") || a).textContent;
    click(kind, label, kind === "email" ? "mailto" : kind === "product-page" ? href : a.href.split("?")[0]);
  }
  document.addEventListener("click", onClick, true);
  document.addEventListener("auxclick", onClick, true);

  window.mhTrack = { view: view, click: click };
  // Pages that aren't the main app (anki.html, ukmla-mnemonics.html) say what they are on the script tag.
  var me = document.currentScript && document.currentScript.dataset.page;
  if (me) view(me);
})();
