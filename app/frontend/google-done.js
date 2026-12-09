"use strict";
// Google sends the browser here after "Continue with Google" or "Connect Google Account".
// In a popup: hand the result to the app window that opened it, then close.
// Without a popup (it was blocked): go on to the app with the result in the address.

const params = new URLSearchParams(location.search);
const result = Object.fromEntries(params);
let waiting = null;
try { waiting = JSON.parse(localStorage.getItem("kf_google_popup") || "null"); } catch (_) { waiting = null; }

if (waiting && Date.now() - waiting.at < 10 * 60 * 1000) {
  localStorage.removeItem("kf_google_popup");
  const channel = new BroadcastChannel("kf-google");
  channel.postMessage({ ...result, nonce: waiting.nonce });
  channel.close();
  document.getElementById("google-done-text").textContent = "Done. You can close this window.";
  window.close();
} else {
  location.replace(`/?${params.toString()}`);
}
