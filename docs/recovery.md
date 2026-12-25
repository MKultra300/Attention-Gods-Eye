# Recover an editorial snapshot

**Keep all external actions on HOLD.** A backup contains editorial versions, local titles, holds and history. It cannot establish the latest consent, account ownership, Stop state, edits made after backup, pending jobs, charges or provider receipts. The emergency viewer does not recover uploads, restore a database, enable publishing, cancel remote work or spend money.

## While the studio works

1. In **System**, select **Save snapshot** after an important edit. Keep the displayed time, workspace and full hexadecimal hash in a separate owner-controlled record. Saving again replaces the local snapshot for that workspace.
2. Use **Recovery page** and **Verify and view snapshot** to check the local backup. This ordinary page requires the studio process. It can invoke Stop with a permitted operator or owner session.
3. The default storage folder is `.runtime` beside the studio. The main workspace uses `studio.snapshot` and the trial workspace uses `lab.snapshot`. These files contain readable editorial data. Storage outside the local machine requires authorization, appropriate access controls, encryption and deletion policy. Keep the verification file `recovery.key` separately protected. Anyone with this file can forge the local MAC. Check the independent receipt as well.
4. Retire superseded and revoked snapshots, keys and controlled copies according to retention limits. If revocation or erasure is uncertain, isolate the data. Do not open it in recovery. Manual snapshots cannot guarantee fifteen-minute recovery points.

## If the app fails

First try the ordinary recovery page at the same studio address with `/recover` appended. Confirm Stop if the service responds. If the host is down, assume all external activity is unknown. Contact the machine owner to start the independent viewer. Do not reuse a browser session as a credential.

### Machine owner

Use a trusted local account and Python 3.11 or newer. Confirm the studio has stopped and the selected port is free. Keep the original evidence unchanged. For a recovery rehearsal, put only the authorized snapshot in a private recovery directory and use the separately protected verification file. Never bring over role keys or session databases. Obtain the hash from the owner’s independent receipt. Supply the actual path and replace the example hash below.

```sh
python3 recovery_host.py --data /path/to/recovery-folder --space studio --port 3000 \
  --mac-key /path/to/protected/recovery.key --sha256 SAVED_SNAPSHOT_HASH
```

For same-machine use, the default data folder is `.runtime` and the default verification file is `recovery.key` in that directory. Choose `--space lab` for the trial workspace. The server binds only to 127.0.0.1. The viewer uses Python's standard library without the studio, stored sessions, web bundle or worker. No external adapter runs.

- The command prints the location of a newly generated private file, never its contents. On that machine use the same studio port and its root path or `/recover`. Enter the temporary access key from the indicated file in the recovery form. Do not place a key in a URL, shell command, chat, ticket or exported proof.
- The viewer checks the exact workspace, pinned digest and MAC at startup and on every authenticated read. It displays the backup time, version count, history count and edited languages with historical statuses. It withholds titles, raw history and all credentials. Submissions accept a new recovery credential for fifteen minutes from startup. Close the browser when finished. Press Ctrl+C in the recovery host to end access and remove the temporary file. A forced termination can leave an expired file behind. A new process issues a different credential.
- Any mismatch, missing evidence, unknown workspace, invalid clock or unavailable port blocks startup or viewing. Preserve the current evidence and inspect a known-good authorized backup against its own receipt. Do not generate a replacement receipt from the questionable copy.

## Before normal operation

Record the outage time, last verified editorial time, gap, actions, responsible owner and remaining risks. Reconcile consent withdrawals, erasure requests, authority, Stop, unknown attempts, pending jobs, provider state, cancellations, invoices and credits independently. Escalate uncertain work. Do not replay any dispatch. There is no automatic promotion from this viewer to a writable host. Keep the old records isolated until the owner approves a separately tested recovery plan.

## Repeat the disposable drill

From the project root run `python3 -m unittest -v tests.test_recovery_host`. It starts and closes a disposable studio, copies its snapshot to a second directory, verifies the historical index on the same loopback port, and restarts the viewer. The test rejects prior credentials, expired access, tampering, mismatched receipts and wrong workspaces. It prints elapsed time from local copy to authenticated response. This test excludes provisioning, off-site transfer and manual review. A different-host restore within 60 minutes, recovery of drafts within 15 minutes and lossless job reconciliation remain unverified.
