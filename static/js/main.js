document.addEventListener("DOMContentLoaded", () => {
  const statusElement = document.querySelector(".status-pill");
  const lastActivityElement = document.getElementById("lastActivity");
  const loginTimeElement = document.getElementById("loginTime");

  async function refreshStatus() {
    if (!statusElement || !lastActivityElement || !loginTimeElement) {
      return;
    }

    try {
      const response = await fetch("/api/status");
      if (!response.ok) {
        return;
      }

      const data = await response.json();
      statusElement.textContent = data.status;
      statusElement.className = `status-pill status-${data.status.toLowerCase()}`;
      lastActivityElement.textContent = data.last_activity;
      loginTimeElement.textContent = data.login_time;
    } catch (error) {
      console.warn("Unable to refresh status", error);
    }
  }

  if (statusElement) {
    refreshStatus();
    setInterval(refreshStatus, 15000);
  }
});
