"use strict";
document.addEventListener("click", async event => {
  const button = event.target.closest("button[data-delete]");
  if (!button) return;
  const title = button.dataset.title;
  if (!window.confirm(title + "\n\nDiesen Lauf samt Einzelergebnissen aus dem Archiv in den lokalen Papierkorb verschieben?")) return;
  button.disabled = true;
  try {
    const res = await fetch("/api/delete", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({id:button.dataset.delete})});
    if (!res.ok) throw Error((await res.json()).error);
    if (location.pathname.replace(/\/$/, "") === "/archiv") location.reload();
    else location.assign("/archiv");
  } catch (error) {
    window.alert(error.message);
    button.disabled = false;
  }
});
