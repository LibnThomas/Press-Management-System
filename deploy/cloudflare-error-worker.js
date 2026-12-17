/*
 * Press Management System - Cloudflare Worker for "the system can't be reached".
 *
 * The app's service worker (templates/sw.js) already shows the app's own page on every phone and
 * computer that has opened the app once. This Worker covers everyone else (a new phone, a new browser):
 * when Cloudflare can't reach the app - the computer that runs it is off, or the tunnel isn't running -
 * it answers with this page instead of Cloudflare's error page. It works on Cloudflare's Free plan.
 *
 * Set up (Cloudflare dashboard, once):
 *   1. Workers & Pages -> Create -> Worker (start from "Hello World"), name it e.g. press-error-page, Deploy.
 *   2. Edit code -> replace everything with this file -> Deploy.
 *   3. The Worker's Settings -> Domains & Routes -> Add -> Route:
 *        route  press.mentorssofttech.win/*   (your app's address)      zone  mentorssofttech.win
 *      Every request still goes to the app through the tunnel; only failures get this page.
 * The Free plan includes 100,000 Worker requests a day.
 */
const UNREACHABLE = [502, 503, 504, 520, 521, 522, 523, 524, 525, 526, 527, 530];
const TITLE = "Press Management System";

export default {
  async fetch(request) {
    let response;
    try {
      response = await fetch(request);
    } catch (err) {
      return unreachable(request);
    }
    return UNREACHABLE.includes(response.status) ? unreachable(request) : response;
  },
};

function unreachable(request) {
  const url = new URL(request.url);
  const wantsJson = url.pathname.startsWith("/api/") || (request.headers.get("Accept") || "").includes("application/json");
  const headers = { "Cache-Control": "no-store", "Retry-After": "30" };
  if (wantsJson) {
    return new Response(JSON.stringify({ detail: "The system can't be reached right now. Please try again in a moment." }),
      { status: 503, headers: { ...headers, "Content-Type": "application/json" } });
  }
  return new Response(PAGE, { status: 503, headers: { ...headers, "Content-Type": "text/html; charset=utf-8" } });
}

const PAGE = `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Can't reach the system · ${TITLE}</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; min-height: 100dvh; display: grid; place-items: center; padding: 1.25rem;
    font: 15px/1.5 "Segoe UI", system-ui, -apple-system, Roboto, Arial, sans-serif; color: #1f2333;
    background: radial-gradient(circle at 18% 8%, #f4e9f7 0, transparent 42%), radial-gradient(circle at 92% 92%, #f4e9f7 0, transparent 40%), #f5f6fa; }
  .card { width: min(460px, 100%); background: #fff; border-radius: 18px; padding: 2rem 1.75rem 1.4rem; text-align: center; box-shadow: 0 20px 60px rgba(40, 20, 70, .14); }
  .logo { width: 88px; height: 88px; margin: 0 auto 1rem; border-radius: 50%; display: grid; place-items: center; background: #f4e9f7; color: #8e24aa; }
  .code { display: inline-block; margin-bottom: .65rem; padding: .2rem .75rem; border-radius: 99px; background: #fff1d6; color: #8a5300;
    font-size: .74rem; font-weight: 800; letter-spacing: .1em; text-transform: uppercase; }
  h1 { margin: 0 0 .5rem; font-size: 1.35rem; line-height: 1.25; }
  p { margin: 0 0 1.25rem; color: #6b7085; }
  button { min-width: 150px; min-height: 42px; padding: .6rem 1.1rem; border-radius: 10px; border: 0; background: #8e24aa; color: #fff; font: inherit; font-weight: 600; cursor: pointer; }
  .status { display: flex; align-items: center; justify-content: center; gap: .5rem; margin-top: 1.1rem; font-size: .86rem; color: #6b7085; }
  .dot { width: 9px; height: 9px; border-radius: 50%; background: #f0a020; animation: pulse 1.2s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: .25; } }
  .foot { margin-top: 1.4rem; padding-top: .9rem; border-top: 1px solid #e3e5ee; font-size: .8rem; color: #6b7085; }
</style></head>
<body><main class="card">
  <div class="logo"><svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9V2h12v7M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><path d="M6 14h12v8H6z"/></svg></div>
  <span class="code">Not connected</span>
  <h1>We can't reach the system right now</h1>
  <p>The computer that runs the ${TITLE} may be switched off, restarting or without internet. Nothing you saved is lost.</p>
  <button type="button" onclick="location.reload()">Try again</button>
  <div class="status" role="status"><span class="dot"></span><span id="t">Trying again in a few seconds…</span></div>
  <div class="foot">${TITLE}</div>
</main>
<script>
  (function () {
    var t = document.getElementById("t"), wait = 5;
    function check() {
      t.textContent = "Checking the connection…";
      fetch("/healthz", { cache: "no-store" }).then(function (r) { return r.ok ? r.text() : ""; }).catch(function () { return ""; })
        .then(function (body) {
          if (body.trim() === "ok") { t.textContent = "Connected again. Opening the page…"; location.reload(); return; }
          wait = Math.min(wait + 5, 30);
          var left = wait;
          t.textContent = "Trying again in " + left + " seconds…";
          var timer = setInterval(function () {
            left -= 1;
            if (left > 0) { t.textContent = "Trying again in " + left + " second" + (left === 1 ? "" : "s") + "…"; return; }
            clearInterval(timer); check();
          }, 1000);
        });
    }
    setTimeout(check, 4000);
  })();
</script></body></html>`;
