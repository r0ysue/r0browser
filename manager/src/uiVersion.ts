// This runs even at the sign-in screen or after the user has stopped the
// service. A new service can reuse the same port and the same open window.
export function watchManagerBuild() {
  const loaded = document.querySelector<HTMLMetaElement>('meta[name="r0-ui-build"]')?.content;
  if (!loaded) return; // Vite development server or static preview.

  let checking = false;
  let reloading = false;
  async function check() {
    // Chrome can mark an app window hidden while it is being restored.
    // Still acknowledge this build so the desktop host need not refresh it.
    if (checking || reloading) return;
    checking = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 3000);
    try {
      const response = await fetch("/api/ui-version", {
        cache: "no-store",
        signal: controller.signal,
      });
      if (!response.ok) return;
      const { revision } = await response.json();
      if (
        typeof revision === "string" &&
        /^[a-f0-9]{64}$/.test(revision) &&
        revision !== loaded
      ) {
        reloading = true;
        window.location.reload();
      }
    } catch {
      // The old service can go offline before the new one is ready.
    } finally {
      window.clearTimeout(timeout);
      checking = false;
    }
  }

  void check();
  window.addEventListener("focus", check);
  window.addEventListener("pageshow", check);
  document.addEventListener("visibilitychange", check);
  window.setInterval(check, 2000);
}
