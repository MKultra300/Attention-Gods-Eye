import { h, icon } from "../dom.js";
import { ago, bytes, plural, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { read } from "../net.js";
import { because, facts, head, wait } from "../parts.js";
import { store } from "../store.js";

const DO = { "recovery.look": "Ask the platforms", "recovery.settle": "Say what it is", "recovery.history": "Accept it" };

export default {
  read: () => read("recovery"),
  view(ctx) {
    const d = ctx.data, now = store.now();
    if (!d) return [head("Recovery"), wait()];
    const b = d.backup, last = b.last?.at || b.last, back = d.mode === "recovering";
    return [head("Recovery", back ? "This computer runs from a backup. Everything can be read. Nothing is sent until these steps are done." : "What happens if this computer breaks, and how to come back."),
      back ? h("section.panel", { key: "todo" }, h("h2", d.ready ? "Everything is settled" : `${plural(d.todo.length, "step")} left`), facts(["Backup from", d.restored?.taken_at || d.restored?.backup_at ? stamp(d.restored.taken_at || d.restored.backup_at) : null], ["Brought back", d.restored?.at && stamp(d.restored.at)]), h("ol.path", d.todo.map((t, i) => h("li", { key: i }, h("div.grow", t.text), button(t.do, t.ref ? { post: t.ref } : {}, { label: DO[t.do] || "Do it", perm: "restore", cls: "primary" })))), d.ready && [h("p", "Publishing stays stopped, and old permissions stay suspended, until you allow them again."), h("div.actions", button("recovery.finish", {}, { label: "Finish the recovery", perm: "restore", cls: "primary" }))]) : null,
      h("section", { key: "b" }, h("h2", "Backup"), b.problem ? because(b.problem) : h("p", `The last backup is from ${stamp(last)}, ${ago(last, now)}. It was read back and compared.`), b.same_disk ? because("The backup folder is on the same disk as the app. If the disk breaks, both are lost. Choose a folder on another disk or in a synchronized folder.") : null,
        facts(["Folder", b.folder], ["Made", "Every 15 minutes, and within seconds after a decision"], ["Protected by", b.protected ? "Your backup passphrase. Nobody can open it without." : "Nothing yet"], ["Copies kept", d.copies.length ? `${d.copies.length}, the oldest from ${stamp(d.copies[0].at)}, ${bytes(d.copies.reduce((n, c) => n + (c.bytes || 0), 0))} in total` : "None"]),
        h("div.actions", button("backup.protect", {}, { label: b.protected ? "Change folder or passphrase" : "Choose a folder and a passphrase", perm: "backup", cls: b.protected ? "" : "primary" }), b.protected && button("backup.make", {}, { label: "Back up now", perm: "backup" }), b.protected && button("backup.test", {}, { label: "Test a restore", perm: "backup" }))),
      h("section", { key: "how" }, h("h2", "If this computer is gone"), h("ol.steps", h("li", "Install the app on another computer and open it."), h("li", "On the first page choose “I have a backup”, then the backup folder and its passphrase."), h("li", "Read-only pages come back first. Then this page shows what has to be settled before anything is posted."), h("li", "The old computer cannot post any more, even if it starts again.")), h("a.btn", { href: "/recovery", target: "_blank", rel: "noopener" }, "Open the recovery page of this computer", icon("external", 16))),
      h("section", { key: "k" }, h("h2", "What a backup would bring back"), h("div.pair", facts(["People", d.people.map((p) => `${p.name} (${p.role})`).join(", ")], ["Permissions in force", d.authorizations.length ? `${d.authorizations.length}, suspended after a restore until you confirm them` : "None"], ["Permissions taken back", d.revoked.authorizations], ["Sources you stopped using", d.revoked.sources.join(", ") || "None"]), facts(["Deleted records", `${d.revoked.deleted_records}, they stay deleted`], ["Open deliveries", d.deliveries.length || "None"], ["Planned at a platform", d.scheduled.length || "None"], ["Reserved money", d.reserved.length ? plural(d.reserved.length, "reservation") : "None"]))),
    ];
  },
};
