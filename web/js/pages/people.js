import { h, icon } from "../dom.js";
import { ago, lang, plural, stamp } from "../fmt.js";
import { ROLE, button, dialog, field, toast, values } from "../forms.js";
import { call, read } from "../net.js";
import { head, table, wait } from "../parts.js";
import { store } from "../store.js";

const WHAT = { readonly: "Sees everything, changes nothing.", reviewer: "Judges finished videos and can stop publishing.", operator: "Runs the daily work: texts, corrections, approvals within your permissions.", owner: "Also decides about money, channels, permissions, people and updates." };
const PERM = { view: "See everything", stop: "Stop publishing", "review.write": "Review videos", "story.write": "Correct stories", "edition.write": "Change editions", "edition.approve": "Approve posts", "recall.write": "Recall and take down", "incident.write": "Handle incidents", "change.propose": "Ask for changes", "workflow.write": "Edit workflows", export: "Download proof", "proof.run": "Run checks", "source.run": "Read sources", "op.cancel": "Cancel posts", resume: "Resume after a stop", "account.write": "Connect channels", "budget.write": "Set limits", "grant.issue": "Allow posting", "grant.revoke": "Take permissions back", "member.write": "Manage people", "secret.write": "Manage keys", "rights.write": "Record rights", "workflow.activate": "Activate workflows", "change.approve": "Approve updates and features", "settings.write": "Change settings", backup: "Back up", restore: "Restore", "money.write": "Record money", "audit.view": "Read the full history", "session.revoke_any": "Sign others out", "experiment.write": "Plan tests", "experiment.approve": "Approve tests", "feature.use": "Use added features" };

async function phrase() {
  const err = h("p.error", { role: "alert", hidden: true });
  const f = h("form.form", { onsubmit: async (e) => { e.preventDefault(); err.hidden = true; try { await call("POST", "/api/passphrase", values(f)); d.close(); toast("Your password is changed. Other devices are signed out."); } catch (x) { err.textContent = x.message; err.hidden = false; } } },
    field({ name: "old", label: "Your password now", type: "passphrase", required: true }), field({ name: "new", label: "The new password", type: "passphrase", required: true, fresh: true, hint: "At least 12 characters. Four or five random words work well." }), field({ name: "again", label: "The new password once more", type: "passphrase", required: true, fresh: true }),
    store.me?.role === "owner" && field({ name: "keep", label: "Keep the permissions I signed. Leave this off if someone else may know the old password.", type: "bool", required: false }), err, h("div.actions", h("button.primary", { type: "submit" }, "Change it"), h("button", { type: "button", onclick: () => d.close() }, "Cancel")));
  const d = dialog("Change your password", f);
}

export default {
  read: () => read("people"),
  view(ctx) {
    const d = ctx.data, now = store.now();
    if (!d) return [head("People"), wait()];
    const all = [...new Set(d.roles.flatMap((r) => r.can))].sort((a, b) => d.roles.filter((r) => r.can.includes(b)).length - d.roles.filter((r) => r.can.includes(a)).length);
    return [head("People", "Everyone has one role in this workspace. The server checks the role for every single action.", button("member.add", {}, { label: "Add a person", ic: "plus", perm: "member.write" })),
      h("ul.stack", { key: "l" }, d.members.map((m) => h("li.panel", { key: m.id }, h("div.row-top", h("h2.grow", m.name, m.id === d.you && h("span.sub", " you")), h("strong", ROLE[m.role] || m.role)), h("p", m.kind === "service" ? "A program, not a person. It can only do what a signed permission lists, and nobody can sign in as it." : WHAT[m.role]), m.disabled_at && h("p.because", icon("lock", 18), `No access since ${stamp(m.disabled_at)}.`),
        m.login && m.login !== m.name.toLowerCase() && h("p.sub", `Signs in as “${m.login}”`),
        m.langs.length ? h("p.sub", `Reads ${m.langs.map(lang).join(", ")}`) : null,
        m.sessions.length ? h("details", { key: "s" }, h("summary", `Signed in on ${plural(m.sessions.length, "device")}`), h("ul.list", m.sessions.map((s) => h("li", { key: s.id }, h("div.grow", s.device || "Unknown device", s.id === store.session.session && h("strong", ", this one"), h("div.sub", `Since ${stamp(s.created_at)}, last used ${ago(s.last_seen, now)}`)), m.id === d.you && h("button.small", { type: "button", onclick: async () => { try { await call("POST", "/api/session/end", { id: s.id }); toast("Signed out there."); ctx.reload(); } catch (e) { toast(e.message, { tone: "bad" }); } } }, "Sign out"))))) : null,
        m.kind === "service" ? null : h("div.actions", m.id === d.you && h("button", { type: "button", onclick: phrase }, "Change password"), button("member.langs", { id: m.id }, { label: "Languages", perm: "member.write" }), m.id !== d.you && button("member.signout", { id: m.id }, { label: "Sign out everywhere", perm: "session.revoke_any" }), m.id !== d.you && !m.disabled_at && button("member.disable", { id: m.id }, { label: "Remove access", perm: "member.write" }))))),
      h("section", { key: "r" }, h("h2", "Who may do what"), table("The owner is asked for the password again for the lines with a lock.", [["Action", (p) => h("span", PERM[p] || p, d.passphrase_again.includes(p) && h("span.lockmark", { title: "Password again" }, icon("lock", 14), h("span.sr", ", password again")))], ...d.roles.filter((r) => r.key !== "service").map((r) => [r.name, (p) => (r.can.includes(p) ? h("span.t-out.tick", icon("check", 18), h("span.sr", "yes")) : h("span.sub", "no"))])], all, (p) => p)),
      h("section", { key: "w" }, h("h2", "Workspaces"), h("p", "A second workspace has its own people, stories, money and channels. Nothing is shared."), h("div.actions", button("workspace.add", {}, { label: "Add a workspace", perm: "member.write" })))];
  },
};
