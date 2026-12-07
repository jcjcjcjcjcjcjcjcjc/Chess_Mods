const createButton = document.getElementById("create");
const modeSelect = document.getElementById("mode");
const joinForm = document.getElementById("join");
const joinInput = document.getElementById("join-code");
const error = document.getElementById("home-error");

createButton.addEventListener("click", async () => {
  error.textContent = "";
  createButton.disabled = true;
  modeSelect.disabled = true;
  try {
    const response = await fetch("/api/rooms", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: modeSelect.value }),
    });
    if (!response.ok) {
      throw new Error("create failed");
    }
    const data = await response.json();
    if (!data.path) {
      throw new Error("missing path");
    }
    window.location.href = data.path;
  } catch (_err) {
    createButton.disabled = false;
    modeSelect.disabled = false;
    error.textContent = "Could not create a room. Try again.";
  }
});

joinForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const code = joinInput.value.trim();
  if (!/^\d{4}$/.test(code)) {
    error.textContent = "Enter the 4-digit room code.";
    return;
  }
  window.location.href = `/room/${code}`;
});
