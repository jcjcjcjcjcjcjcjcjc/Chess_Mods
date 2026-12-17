const createButton = document.getElementById("create");
const modeButtons = [...document.querySelectorAll(".mode-choice")];
const joinForm = document.getElementById("join");
const joinInput = document.getElementById("join-code");
const error = document.getElementById("home-error");
let selectedMode = "standard";

function selectMode(mode) {
  selectedMode = mode;
  for (const button of modeButtons) {
    const on = button.dataset.mode === mode;
    button.classList.toggle("is-selected", on);
    button.setAttribute("aria-pressed", on ? "true" : "false");
  }
}

for (const button of modeButtons) {
  button.addEventListener("click", () => selectMode(button.dataset.mode));
}

function setModesDisabled(disabled) {
  createButton.disabled = disabled;
  for (const button of modeButtons) button.disabled = disabled;
}

createButton.addEventListener("click", async () => {
  error.textContent = "";
  setModesDisabled(true);
  try {
    const response = await fetch("/api/rooms", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: selectedMode }),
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
    setModesDisabled(false);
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
