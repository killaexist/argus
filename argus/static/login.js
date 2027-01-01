"use strict";

const form = document.getElementById("login-form");
const errorNode = document.getElementById("login-error");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = form.querySelector("button[type=submit]");
  submit.disabled = true;
  errorNode.hidden = true;
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({
        username: document.getElementById("username").value.trim(),
        password: document.getElementById("password").value,
      }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const wait = response.headers.get("Retry-After");
      throw new Error(data.error + (wait ? ` (${Math.ceil(wait / 60)} мин)` : ""));
    }
    window.location.replace("/");
  } catch (error) {
    errorNode.textContent = error.message || "Ошибка входа";
    errorNode.hidden = false;
    form.classList.remove("shake");
    requestAnimationFrame(() => form.classList.add("shake"));
    document.getElementById("password").select();
  } finally {
    submit.disabled = false;
  }
});

document.getElementById("username").focus();
