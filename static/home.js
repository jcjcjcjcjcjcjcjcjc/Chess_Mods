const createButton = document.getElementById("create");
const joinForm = document.getElementById("join");
const joinInput = document.getElementById("join-code");
const error = document.getElementById("home-error");

createButton.addEventListener("click", async () => {
  error.textContent = "";
  createButton.disabled = true;
  try {
    const response = await fetch("/api/rooms", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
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
    error.textContent = "Could not create a room. Try again.";
  }
});

joinForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const code = joinInput.value.trim().toLowerCase();
  if (!/^[a-z0-9]{6}$/.test(code)) {
    error.textContent = "Enter the 6-character room code.";
    return;
  }
  window.location.href = `/room/${code}`;
});
