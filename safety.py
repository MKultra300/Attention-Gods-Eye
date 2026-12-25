"""Durable workspace controls plus a strictly local, opt-in test simulator.

Only Safety is used by the server. It must authenticate and authorize callers
before invoking these methods. No method makes a network call or spends money.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import sqlite3
import time
from uuid import uuid4


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _tag(value):
    """Use stable receipt references without exposing raw user or account IDs."""
    return sha256(str(value).encode()).hexdigest()[:16]


def _units(amount):
    if type(amount) is not int or not 0 <= amount <= 10**12:
        raise ValueError("Expected bounded nonnegative integer units")
    return amount


def _id(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError("Invalid identifier")
    return value


_SCHEMA = """
CREATE TABLE IF NOT EXISTS safe_control (
    workspace TEXT PRIMARY KEY, epoch INTEGER NOT NULL DEFAULT 1,
    stopped INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS safe_pause (
    workspace TEXT, channel TEXT, PRIMARY KEY (workspace, channel)
);
CREATE TABLE IF NOT EXISTS safe_receipts (
    id INTEGER PRIMARY KEY, workspace TEXT, actor TEXT, kind TEXT, channel TEXT,
    operation TEXT, epoch INTEGER, receivedAt TEXT, committedAt TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS safe_recent ON safe_receipts(workspace, id DESC);
CREATE TRIGGER IF NOT EXISTS safe_no_edit BEFORE UPDATE ON safe_receipts
BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER IF NOT EXISTS safe_no_erase BEFORE DELETE ON safe_receipts
BEGIN SELECT RAISE(ABORT, 'append only'); END;

-- The remaining tables are for the local simulator only.
CREATE TABLE IF NOT EXISTS safe_accounts (
    workspace TEXT PRIMARY KEY, owner TEXT, cap INTEGER
);
CREATE TABLE IF NOT EXISTS safe_editions (
    workspace TEXT, edition TEXT, channel TEXT, account TEXT, dependencies TEXT,
    operator TEXT, epoch INTEGER, expires REAL, frozen INTEGER DEFAULT 0,
    PRIMARY KEY (workspace, edition)
);
CREATE TABLE IF NOT EXISTS safe_operations (
    workspace TEXT, operation TEXT, edition TEXT, epoch INTEGER, request TEXT,
    maximum INTEGER, estimate INTEGER, retries INTEGER, attempts INTEGER DEFAULT 0,
    status TEXT, hold TEXT, inflight INTEGER DEFAULT 0, cancelRequested INTEGER DEFAULT 0,
    revision INTEGER DEFAULT 0, post TEXT, visibility TEXT, analytics TEXT,
    settled INTEGER DEFAULT 0, PRIMARY KEY (workspace, operation)
);
CREATE UNIQUE INDEX IF NOT EXISTS safe_single_post
ON safe_operations(workspace, edition) WHERE hold IS NULL;
CREATE TABLE IF NOT EXISTS safe_provider (
    workspace TEXT, operation TEXT, account TEXT, post TEXT, status TEXT,
    visibility TEXT, analytics TEXT, revision INTEGER DEFAULT 1, correction TEXT,
    PRIMARY KEY (workspace, operation), UNIQUE (workspace, account, post)
);
CREATE TABLE IF NOT EXISTS safe_incidents (
    workspace TEXT, dependency TEXT, PRIMARY KEY (workspace, dependency)
);
CREATE TABLE IF NOT EXISTS safe_remedies (
    workspace TEXT, edition TEXT, action TEXT, replacement TEXT, epoch INTEGER,
    state TEXT, PRIMARY KEY (workspace, edition)
);
CREATE TABLE IF NOT EXISTS safe_ledger (
    workspace TEXT, event TEXT, operation TEXT, kind TEXT, amount INTEGER,
    PRIMARY KEY (workspace, event)
);
"""


class Safety:
    def __init__(self, path):
        self.path = path
        db = self._open()
        try:
            db.executescript(_SCHEMA)
        finally:
            db.close()

    def _open(self):
        db = sqlite3.connect(self.path, timeout=1.25, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        return db

    @contextmanager
    def _tx(self, workspace):
        _id(workspace)
        db = self._open()
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT OR IGNORE INTO safe_control(workspace) VALUES (?)", (workspace,)
            )
            yield db
            db.commit()
        finally:
            db.close()  # also rolls back an interrupted or rejected transaction

    @staticmethod
    def _guard(db, workspace, epoch=None):
        row = db.execute(
            "SELECT * FROM safe_control WHERE workspace=?", (workspace,)
        ).fetchone()
        if type(epoch) is not int or row["epoch"] != epoch:
            raise ValueError("Stale or missing workspace epoch")
        return row

    @staticmethod
    def _log(
        db,
        workspace,
        actor,
        kind,
        channel=None,
        operation=None,
        detail="",
        received=None,
    ):
        stamp = _stamp()
        db.execute(
            """INSERT INTO safe_receipts
            (workspace,actor,kind,channel,operation,epoch,receivedAt,committedAt,detail)
            SELECT workspace,?,?,?,?,epoch,?,?,? FROM safe_control WHERE workspace=?""",
            (
                _tag(actor),
                kind,
                channel,
                _tag(operation) if operation else None,
                received or stamp,
                stamp,
                detail,
                workspace,
            ),
        )

    @staticmethod
    def _budget(db, workspace):
        account = db.execute(
            "SELECT cap FROM safe_accounts WHERE workspace=?", (workspace,)
        ).fetchone()
        cap = account["cap"] if account else 0
        rows = db.execute(
            """SELECT o.operation, o.maximum, o.estimate, o.settled,
                 SUM(CASE WHEN kind='charge' THEN amount ELSE 0 END) AS charges,
                 SUM(CASE WHEN kind='shared' THEN amount ELSE 0 END) AS shared,
                 SUM(CASE WHEN kind='credit' THEN amount ELSE 0 END) AS credits,
                 SUM(CASE WHEN kind='overhead' THEN amount ELSE 0 END) AS overhead,
                 COUNT(CASE WHEN kind='overhead' THEN 1 END) AS overheadReports,
                 SUM(CASE WHEN kind='revenue' THEN amount END) AS revenue
            FROM safe_operations o LEFT JOIN safe_ledger l USING(workspace,operation)
            WHERE o.workspace=? AND o.hold IS NULL GROUP BY o.operation""",
            (workspace,),
        ).fetchall()

        def total(key):
            return sum(row[key] for row in rows)

        actual = total("charges") + total("shared") - total("credits")
        overhead = total("overhead")
        reserved = sum(
            row["maximum"] - row["charges"] - row["shared"] - row["overhead"]
            for row in rows
            if not row["settled"]
        )
        known = sum(row["revenue"] or 0 for row in rows)
        unknown = sum(row["revenue"] is None for row in rows)
        overhead_unknown = sum(not row["overheadReports"] for row in rows)
        unsettled = sum(not row["settled"] for row in rows)
        return {
            "limit": cap,
            "reserved": reserved,
            "available": cap - actual - overhead - reserved,
            "estimate": total("estimate")
            if all(r["estimate"] is not None for r in rows)
            else None,
            "actual": actual,
            "shared": total("shared"),
            "credits": total("credits"),
            "unsettled": unsettled,
            "unknownOverhead": overhead_unknown,
            "overhead": overhead,
            "knownRevenue": known,
            "unknownRevenue": unknown,
            "revenue": None if unknown or not rows else known,
            "contribution": None if unknown or not rows else known - actual,
            "profit": None
            if unknown or unsettled or overhead_unknown or not rows
            else known - actual - overhead,
        }

    def _snapshot(self, db, workspace):
        control = db.execute(
            "SELECT * FROM safe_control WHERE workspace=?", (workspace,)
        ).fetchone()
        paused = db.execute(
            "SELECT channel FROM safe_pause WHERE workspace=? ORDER BY channel",
            (workspace,),
        ).fetchall()
        receipts = db.execute(
            """SELECT id,actor,kind,channel,operation,epoch,receivedAt,committedAt,detail
            FROM safe_receipts WHERE workspace=? ORDER BY id DESC LIMIT 50""",
            (workspace,),
        ).fetchall()
        ops = db.execute(
            """SELECT operation,status,inflight,cancelRequested FROM safe_operations
                            WHERE workspace=? ORDER BY operation""",
            (workspace,),
        ).fetchall()
        return {
            "stopped": bool(control["stopped"]),
            "epoch": control["epoch"],
            "paused": [row[0] for row in paused],
            "publishing": False,
            "receipts": [dict(row) for row in receipts],
            "budget": self._budget(db, workspace),
            "inFlight": [r["operation"] for r in ops if r["inflight"]],
            "cancellationPending": [
                r["operation"] for r in ops if r["cancelRequested"]
            ],
            "incidents": [
                r[0]
                for r in db.execute(
                    "SELECT dependency FROM safe_incidents WHERE workspace=?",
                    (workspace,),
                )
            ],
            **{
                status: [r["operation"] for r in ops if r["status"] == status]
                for status in ("scheduled", "unknown", "cancelled")
            },
        }

    def state(self, workspace):
        with self._tx(workspace) as db:
            return self._snapshot(db, workspace)

    def _control(self, workspace, actor, kind, epoch=None, channel=None):
        received = _stamp()
        with self._tx(workspace) as db:
            if kind != "stop":
                control = self._guard(db, workspace, epoch)
                if kind == "resume" and not control["stopped"]:
                    raise ValueError("Workspace is not stopped")
            if kind == "unpause":
                if (
                    db.execute(
                        "DELETE FROM safe_pause WHERE workspace=? AND channel=?",
                        (workspace, _id(channel)),
                    ).rowcount
                    != 1
                ):
                    raise ValueError("Channel is not paused")
            if kind == "pause":
                db.execute(
                    "INSERT OR IGNORE INTO safe_pause VALUES (?,?)",
                    (workspace, _id(channel)),
                )
            db.execute(
                """UPDATE safe_control SET epoch=epoch+1,
                stopped=CASE ? WHEN 'stop' THEN 1 WHEN 'resume' THEN 0 ELSE stopped END
                WHERE workspace=?""",
                (kind, workspace),
            )
            if kind != "resume":
                db.execute(
                    """UPDATE safe_operations SET cancelRequested=1
                    WHERE workspace=? AND status IN ('uploaded','processing','scheduled','unknown')
                    AND edition IN (SELECT edition FROM safe_editions WHERE workspace=?
                                     AND (? IS NULL OR channel=?))""",
                    (workspace, workspace, channel, channel),
                )
            self._log(db, workspace, actor, kind, channel, received=received)
            return self._snapshot(db, workspace)

    def stop(self, workspace, actor):
        """Fail closed even if the caller's cached edition or epoch is stale."""
        return self._control(workspace, actor, "stop")

    def pause(self, workspace, actor, channel, epoch):
        return self._control(workspace, actor, "pause", epoch, channel)

    def unpause(self, workspace, actor, channel, epoch):
        return self._control(workspace, actor, "unpause", epoch, channel)

    def resume(self, workspace, actor, epoch):
        """Caller must demand fresh authentication. This never enables publishing."""
        return self._control(workspace, actor, "resume", epoch)

    def invalidate(self, workspace, actor, epoch):
        return self._control(workspace, actor, "invalidate", epoch)


class Simulation(Safety):
    """Offline exercise of the dispatch boundary. Never mount these methods on HTTP.

    Actors are trusted identities from a test fixture, not authentication tokens.
    An owner controls the ledger, evidence and approval. A delegated operator can
    reserve and send only the exact edition approved for its account and channel.
    """

    @staticmethod
    def _owner(db, workspace, actor):
        if not db.execute(
            "SELECT 1 FROM safe_accounts WHERE workspace=? AND owner=?",
            (workspace, _id(actor)),
        ).fetchone():
            raise PermissionError("Workspace owner required")

    @staticmethod
    def _edition(db, workspace, edition):
        row = db.execute(
            "SELECT * FROM safe_editions WHERE workspace=? AND edition=?",
            (workspace, _id(edition)),
        ).fetchone()
        if not row:
            raise ValueError("Unknown edition")
        return row

    @staticmethod
    def _operation(db, workspace, operation):
        row = db.execute(
            "SELECT * FROM safe_operations WHERE workspace=? AND operation=?",
            (workspace, _id(operation)),
        ).fetchone()
        if not row:
            raise ValueError("Unknown operation")
        return row

    def _scope(self, db, workspace, actor, edition, epoch, approving=False):
        control = self._guard(db, workspace, epoch)
        item = self._edition(db, workspace, edition)
        paused = db.execute(
            "SELECT 1 FROM safe_pause WHERE workspace=? AND channel=?",
            (workspace, item["channel"]),
        ).fetchone()
        if control["stopped"] or paused or item["frozen"]:
            raise ValueError("Workspace, channel or edition held")
        if not approving and (
            item["operator"] != actor
            or item["epoch"] != epoch
            or item["expires"] is None
            or item["expires"] <= time.time()
        ):
            raise PermissionError("No current approval for this edition and operator")
        return item

    def create(self, workspace, owner, cap):
        with self._tx(workspace) as db:
            db.execute(
                "INSERT INTO safe_accounts VALUES (?,?,?)",
                (workspace, _id(owner), _units(cap)),
            )
            self._log(db, workspace, owner, "simulation-created")

    def draft(self, workspace, actor, edition, channel, account, dependencies):
        with self._tx(workspace) as db:
            self._owner(db, workspace, actor)
            deps = sorted({_id(dep) for dep in dependencies})
            for dep in deps:
                if db.execute(
                    "SELECT 1 FROM safe_incidents WHERE workspace=? AND dependency=?",
                    (workspace, dep),
                ).fetchone():
                    raise ValueError("Revoked dependency")
            db.execute(
                """INSERT INTO safe_editions(workspace,edition,channel,account,dependencies)
                VALUES (?,?,?,?,?)""",
                (workspace, _id(edition), _id(channel), _id(account), json.dumps(deps)),
            )

    def approve(self, workspace, actor, edition, operator, epoch, *, seconds=300):
        with self._tx(workspace) as db:
            self._owner(db, workspace, actor)
            item = self._scope(db, workspace, actor, edition, epoch, approving=True)
            if item["epoch"] is not None:
                raise ValueError("Use a new immutable edition for a new approval")
            db.execute(
                """UPDATE safe_editions SET operator=?, epoch=?, expires=?
                WHERE workspace=? AND edition=?""",
                (
                    _id(operator),
                    epoch,
                    time.time() + _units(seconds),
                    workspace,
                    edition,
                ),
            )
            self._log(db, workspace, actor, "approved", item["channel"])

    def reserve(
        self,
        workspace,
        actor,
        operation,
        edition,
        epoch,
        *,
        job,
        agent=0,
        retry=0,
        retries=0,
        estimate=None,
    ):
        """Reserve the ceiling for a single post and all its possible retries."""
        with self._tx(workspace) as db:
            item = self._scope(db, workspace, actor, edition, epoch)
            costs = [job, agent, retry, retries]
            for amount in costs + [estimate]:
                if amount is not None:
                    _units(amount)
            key = json.dumps([edition, epoch, costs, estimate])
            existing = db.execute(
                "SELECT * FROM safe_operations WHERE workspace=? AND operation=?",
                (workspace, _id(operation)),
            ).fetchone()
            if existing:
                if existing["request"] != key:
                    raise ValueError("Conflicting operation ID")
                return dict(existing)
            if db.execute(
                """SELECT 1 FROM safe_operations
                WHERE workspace=? AND edition=? AND hold IS NULL""",
                (workspace, edition),
            ).fetchone():
                raise ValueError("Edition already reserved")
            maximum, hold = None, "unbounded"
            if None not in costs:
                maximum = _units(job + agent + retry * retries)
                if estimate is not None and estimate > maximum:
                    raise ValueError("Estimate above maximum")
                hold = (
                    "unaffordable"
                    if maximum > self._budget(db, workspace)["available"]
                    else None
                )
            status = "held" if hold else "queued"
            db.execute(
                """INSERT INTO safe_operations
                (workspace,operation,edition,epoch,request,maximum,estimate,retries,status,hold)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    workspace,
                    operation,
                    edition,
                    epoch,
                    key,
                    maximum,
                    estimate,
                    retries,
                    status,
                    hold,
                ),
            )
            self._log(
                db, workspace, actor, status, item["channel"], operation, hold or ""
            )
            return dict(self._operation(db, workspace, operation))

    def dispatch(
        self, workspace, actor, operation, epoch, *, before_send=None, after_send=None
    ):
        """A claim survives a worker crash. Only a verified absence permits retry.

        The two hooks let tests interrupt at real transaction boundaries. No
        untrusted code runs while the write lock or simulated provider is held.
        """
        with self._tx(workspace) as db:
            op = self._operation(db, workspace, operation)
            item = self._scope(db, workspace, actor, op["edition"], epoch)
            if (
                op["epoch"] != epoch
                or op["settled"]
                or op["cancelRequested"]
                or op["status"] not in ("queued", "failed")
                or op["post"]
                or op["attempts"] > op["retries"]
            ):
                raise ValueError("Dispatch held. Reconcile before retry")
            attempt = op["attempts"] + 1
            db.execute(
                """UPDATE safe_operations SET status='unknown',inflight=1,attempts=?
                WHERE workspace=? AND operation=?""",
                (attempt, workspace, operation),
            )
            self._log(db, workspace, actor, "claimed", item["channel"], operation)
        if before_send:
            before_send()
        # The local provider participates in the same writer order as Stop.
        # A real remote provider cannot share this SQLite transaction.
        with self._tx(workspace) as db:
            op = self._operation(db, workspace, operation)
            item = self._scope(db, workspace, actor, op["edition"], epoch)
            if (
                op["attempts"] != attempt
                or not op["inflight"]
                or op["cancelRequested"]
                or op["settled"]
                or op["epoch"] != epoch
            ):
                raise ValueError("Fenced attempt")
            db.execute(
                """INSERT INTO safe_provider(workspace,operation,account,post,status)
                VALUES (?,?,?,?,'uploaded')""",
                (workspace, operation, item["account"], uuid4().hex),
            )
            self._log(
                db, workspace, actor, "simulated-send", item["channel"], operation
            )
        if after_send:
            after_send()
        return self.reconcile(workspace, actor, operation)

    def provider_status(self, workspace, actor, operation, status, *, analytics=None):
        """Drive a local provider fixture independently of the app's observation."""
        transitions = {
            "uploaded": {"processing", "failed"},
            "processing": {"scheduled", "private", "public", "failed"},
            "scheduled": {"private", "public", "failed"},
            "private": {"public"},
            "public": set(),
            "failed": set(),
        }
        with self._tx(workspace) as db:
            self._owner(db, workspace, actor)
            op = self._operation(db, workspace, operation)
            row = db.execute(
                "SELECT * FROM safe_provider WHERE workspace=? AND operation=?",
                (workspace, operation),
            ).fetchone()
            if (
                not row
                or status not in transitions
                or (
                    status != row["status"]
                    and status not in transitions.get(row["status"], set())
                )
            ):
                raise ValueError("Invalid provider transition")
            if status != row["status"] and status != "failed":
                edition = self._edition(db, workspace, op["edition"])
                self._scope(
                    db, workspace, edition["operator"], op["edition"], op["epoch"]
                )
            if analytics is not None:
                if (
                    not isinstance(analytics, dict)
                    or not analytics
                    or set(analytics) - {"views", "likes"}
                ):
                    raise ValueError("Invalid analytics")
                for value in analytics.values():
                    _units(value)
            db.execute(
                """UPDATE safe_provider SET status=?,visibility=?,analytics=?,revision=revision+1
                WHERE workspace=? AND operation=?""",
                (
                    status,
                    status if status in ("private", "public") else None,
                    json.dumps(analytics)
                    if analytics is not None
                    else row["analytics"],
                    workspace,
                    operation,
                ),
            )

    def reconcile(self, workspace, actor, operation, *, callback=None, available=True):
        """Only a fresh provider read counts as evidence. A callback is a hint."""
        with self._tx(workspace) as db:
            op = self._operation(db, workspace, operation)
            item = self._edition(db, workspace, op["edition"])
            if item["operator"] != actor:
                self._owner(db, workspace, actor)
            if not available:
                raise ValueError("Provider unavailable. Keep current hold")
            row = db.execute(
                "SELECT * FROM safe_provider WHERE workspace=? AND operation=?",
                (workspace, operation),
            ).fetchone()
            if callback is not None and (
                not row or callback != (row["account"], row["post"])
            ):
                raise ValueError("Unverified callback")
            if not row:
                if op["post"]:
                    raise ValueError("Missing provider record")
                if op["inflight"]:
                    # In this mock only, a serialized miss proves no send.
                    # Fencing the old claim also prevents a delayed worker sending later.
                    db.execute(
                        """UPDATE safe_operations SET status='failed', inflight=0,cancelRequested=0
                        WHERE workspace=? AND operation=?""",
                        (workspace, operation),
                    )
                    self._log(
                        db,
                        workspace,
                        actor,
                        "verified-absent",
                        item["channel"],
                        operation,
                    )
            elif row["account"] != item["account"] or (
                op["post"] and row["post"] != op["post"]
            ):
                raise ValueError("Account or post mismatch")
            elif row["revision"] > op["revision"]:
                pending = (
                    op["cancelRequested"]
                    if row["status"] in ("uploaded", "processing", "scheduled")
                    else 0
                )
                db.execute(
                    """UPDATE safe_operations SET status=?,visibility=?,post=?,analytics=?,
                    revision=?,inflight=0,cancelRequested=? WHERE workspace=? AND operation=?""",
                    (
                        row["status"],
                        row["visibility"],
                        row["post"],
                        row["analytics"],
                        row["revision"],
                        pending,
                        workspace,
                        operation,
                    ),
                )
                self._log(
                    db,
                    workspace,
                    actor,
                    "observed",
                    item["channel"],
                    operation,
                    row["status"],
                )
                if row["status"] in ("cancelled", "withdrawn") or row["correction"]:
                    db.execute(
                        """UPDATE safe_remedies SET state='confirmed' WHERE workspace=? AND edition=?
                       AND state='submitted'""",
                        (workspace, op["edition"]),
                    )
            current = self._operation(db, workspace, operation)
            missing = [
                key
                for key in ("post", "visibility", "analytics")
                if current[key] is None
            ]
            return {
                "account": item["account"],
                "post": current["post"],
                "status": current["status"],
                "visibility": current["visibility"],
                "revision": current["revision"],
                "analytics": json.loads(current["analytics"])
                if current["analytics"]
                else None,
                "missing": (
                    ["account", "providerStatus"] if not current["post"] else []
                )
                + missing,
                "publicVerified": current["status"] == "public"
                and current["visibility"] == "public",
            }

    def revoke(self, workspace, actor, dependency, epoch):
        """Freeze every reference to an asset or claim, including unsent drafts."""
        with self._tx(workspace) as db:
            self._owner(db, workspace, actor)
            self._guard(db, workspace, epoch)
            db.execute(
                "INSERT OR IGNORE INTO safe_incidents VALUES (?,?)",
                (workspace, _id(dependency)),
            )
            for item in self._dependents(db, workspace, dependency):
                db.execute(
                    "UPDATE safe_editions SET frozen=1 WHERE workspace=? AND edition=?",
                    (workspace, item["edition"]),
                )
                db.execute(
                    """UPDATE safe_operations SET cancelRequested=1 WHERE workspace=?
                    AND edition=? AND status IN ('uploaded','processing','scheduled','unknown')""",
                    (workspace, item["edition"]),
                )
            self._log(
                db, workspace, actor, "dependency-revoked", detail=_tag(dependency)
            )

    @staticmethod
    def _dependents(db, workspace, dependency):
        rows = db.execute(
            """SELECT e.edition, e.channel, e.dependencies, e.frozen,
                COALESCE(o.status,'draft') AS status, o.cancelRequested,
                r.action AS remedy, r.state AS confirmation FROM safe_editions e
                LEFT JOIN safe_operations o ON o.workspace=e.workspace
                    AND o.edition=e.edition AND o.hold IS NULL
                LEFT JOIN safe_remedies r ON r.workspace=e.workspace AND r.edition=e.edition
                WHERE e.workspace=? ORDER BY e.edition""",
            (workspace,),
        )
        return [
            dict(row) for row in rows if dependency in json.loads(row["dependencies"])
        ]

    def trace(self, workspace, actor, dependency):
        with self._tx(workspace) as db:
            self._owner(db, workspace, actor)
            return self._dependents(db, workspace, dependency)

    def request_remedy(
        self, workspace, actor, operation, action, epoch, *, replacement=None
    ):
        with self._tx(workspace) as db:
            self._owner(db, workspace, actor)
            self._guard(db, workspace, epoch)
            op = self._operation(db, workspace, operation)
            edition = self._edition(db, workspace, op["edition"])
            if action == "cancel" and op["status"] in (
                "scheduled",
                "uploaded",
                "processing",
            ):
                if not op["cancelRequested"]:
                    raise ValueError("No cancellation requested")
            elif action in ("correct", "withdraw") and op["status"] in (
                "public",
                "private",
            ):
                if not edition["frozen"]:
                    raise ValueError("No incident")
            else:
                raise ValueError("Invalid action for current evidence")
            if action == "correct":
                revised = self._scope(
                    db, workspace, actor, replacement, epoch, approving=True
                )
                if (
                    edition["channel"] != revised["channel"]
                    or edition["account"] != revised["account"]
                ):
                    raise ValueError("Account or channel mismatch")
            elif replacement is not None:
                raise ValueError("Unexpected replacement")
            changed = db.execute(
                """INSERT INTO safe_remedies VALUES (?,?,?,?,?,'requested')
                ON CONFLICT(workspace,edition) DO UPDATE SET action=excluded.action,
                    replacement=excluded.replacement,epoch=excluded.epoch,state='requested'
                WHERE state='requested'""",
                (workspace, op["edition"], action, replacement, epoch),
            ).rowcount
            if not changed:
                raise ValueError("Remedy already submitted")
            self._log(
                db, workspace, actor, "requested", edition["channel"], operation, action
            )

    def submit_remedy(self, workspace, actor, operation, epoch):
        """Provider accepts the change. Reconciliation must still observe it."""
        with self._tx(workspace) as db:
            self._owner(db, workspace, actor)
            self._guard(db, workspace, epoch)
            op = self._operation(db, workspace, operation)
            request = db.execute(
                """SELECT * FROM safe_remedies WHERE workspace=? AND edition=?
                AND epoch=? AND state='requested'""",
                (workspace, op["edition"], epoch),
            ).fetchone()
            if not request:
                raise ValueError("No current request")
            action = request["action"]
            if action == "correct":
                self._scope(
                    db, workspace, actor, request["replacement"], epoch, approving=True
                )
            status = {"withdraw": "withdrawn", "cancel": "cancelled"}.get(action)
            updated = db.execute(
                """UPDATE safe_provider SET correction=?, status=COALESCE(?,status),
                visibility=CASE WHEN ? IS NULL THEN visibility END, revision=revision+1
                WHERE workspace=? AND operation=? AND revision=? AND post=?""",
                (
                    request["replacement"],
                    status,
                    status,
                    workspace,
                    operation,
                    op["revision"],
                    op["post"],
                ),
            ).rowcount
            if updated != 1:
                raise ValueError("Refresh provider evidence")
            db.execute(
                "UPDATE safe_remedies SET state='submitted' WHERE workspace=? AND edition=?",
                (workspace, op["edition"]),
            )
            self._log(
                db, workspace, actor, "submitted", operation=operation, detail=action
            )

    def record(self, workspace, actor, operation, event, kind, amount):
        """Idempotent settlement events. A shared invoice has one global workspace ID."""
        if kind not in ("charge", "shared", "credit", "overhead", "revenue"):
            raise ValueError("Unknown ledger event")
        _units(amount)
        with self._tx(workspace) as db:
            self._owner(db, workspace, actor)
            op = self._operation(db, workspace, operation)
            if op["hold"]:
                raise ValueError("No reservation")
            existing = db.execute(
                "SELECT operation,kind,amount FROM safe_ledger WHERE workspace=? AND event=?",
                (workspace, _id(event)),
            ).fetchone()
            if existing:
                if tuple(existing) != (operation, kind, amount):
                    raise ValueError("Conflicting event ID")
                return self._budget(db, workspace)
            db.execute(
                "INSERT INTO safe_ledger VALUES (?,?,?,?,?)",
                (workspace, event, operation, kind, amount),
            )
            direct, overhead, credits = db.execute(
                """SELECT
                SUM(CASE WHEN kind IN ('charge','shared') THEN amount ELSE 0 END),
                SUM(CASE WHEN kind='overhead' THEN amount ELSE 0 END),
                SUM(CASE WHEN kind='credit' THEN amount ELSE 0 END)
                FROM safe_ledger WHERE workspace=? AND operation=?""",
                (workspace, operation),
            ).fetchone()
            budget = self._budget(db, workspace)
            if (
                credits > direct
                or direct + overhead > op["maximum"]
                or budget["available"] < 0
            ):
                raise ValueError(
                    "Cost or credit exceeds authorization. Manual resolution required"
                )
            self._log(
                db, workspace, actor, kind, operation=operation, detail=_tag(event)
            )
            return budget

    def settle(self, workspace, actor, operation):
        """Release remaining units only after explicit owner reconciliation."""
        with self._tx(workspace) as db:
            self._owner(db, workspace, actor)
            op = self._operation(db, workspace, operation)
            if op["status"] not in (
                "cancelled",
                "withdrawn",
                "failed",
                "public",
                "private",
            ):
                raise ValueError("Unresolved operation")
            if not op["settled"]:
                db.execute(
                    "UPDATE safe_operations SET settled=1 WHERE workspace=? AND operation=?",
                    (workspace, operation),
                )
                self._log(db, workspace, actor, "settled", operation=operation)
            return self._budget(db, workspace)
