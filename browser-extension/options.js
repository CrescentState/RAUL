async function refresh() {
  const status = document.getElementById("status");
  try {
    const saved = await chrome.storage.local.get(["profileId"]);
    if (!saved.profileId) {
      status.textContent = "The extension is initializing. Refresh shortly.";
      return;
    }
    const native = await chrome.runtime.sendNativeMessage("org.raul.browser", {
      action: "connect", profileId: saved.profileId
    });
    if (native.error) throw new Error(native.error);
    status.textContent = `${native.browser} — ${native.profile || "Unnamed profile"}`;
  } catch (error) {
    status.textContent = `Connector unavailable: ${error.message || error}`;
  }
}
document.getElementById("refresh").addEventListener("click", refresh);
refresh();
