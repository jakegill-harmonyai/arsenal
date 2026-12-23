import { createRoot } from "react-dom/client";
import { mountRegistrar } from "./workspace";

const root = createRoot(document.getElementById("root")!);
let dirty = false;
let position = history.state?.position ?? 0;
history.replaceState({ position }, "");
const render = mountRegistrar(
  root,
  "/api",
  "/",
  (path) => {
    if (dirty && !window.confirm("Discard unsaved changes?")) return;
    history.pushState({ position: ++position }, "", path);
    render(new URL(location.href));
  },
  (value) => {
    dirty = value;
  },
);
render(new URL(location.href));
window.addEventListener("popstate", (event) => {
  const next = event.state?.position;
  if (next === position) return;
  if (
    Number.isInteger(next) &&
    dirty &&
    !window.confirm("Discard unsaved changes?")
  ) {
    history.go(position - next);
    return;
  }
  position = next ?? 0;
  render(new URL(location.href));
});
window.addEventListener("beforeunload", (event) => {
  if (dirty) {
    event.preventDefault();
    event.returnValue = true;
  }
});
