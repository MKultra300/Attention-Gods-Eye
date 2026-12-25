const byId = (id) => document.getElementById(id);
async function request(path, data) {
  const res = await fetch(
    "/" + path,
    data
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Attention": "local",
          },
          body: JSON.stringify(data),
        }
      : {},
  );
  const out = await res.json();
  if (!res.ok) throw Error(out.error);
  return out;
}
async function refresh() {
  try {
    const s = await request("state");
    byId("state").textContent =
      s.space +
      " · " +
      s.role +
      " · " +
      (s.safe.stopped ? "Stopped" : "Publishing disabled") +
      " · " +
      s.safe.epoch +
      " · " +
      s.time;
    byId("stop").disabled = !s.allowed.includes("stop");
    byId("login").hidden = true;
  } catch (e) {
    byId("state").textContent = "Unverified · " + e.message;
    byId("login").hidden = false;
    byId("result").textContent = "";
  }
}
byId("login").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await request("login", Object.fromEntries(new FormData(e.target)));
    e.target.reset();
    await refresh();
  } catch (err) {
    byId("state").textContent = err.message;
  }
};
byId("stop").onclick = async () => {
  try {
    await request("action", { action: "stop" });
    await refresh();
  } catch {
    byId("state").textContent = "Stop unconfirmed · verify before resuming";
  }
};
byId("view").onclick = async () => {
  try {
    byId("result").textContent = JSON.stringify(
      await request("snapshot"),
      null,
      2,
    );
  } catch (e) {
    byId("result").textContent = e.message;
  }
};
byId("refresh").onclick = refresh;
refresh();
