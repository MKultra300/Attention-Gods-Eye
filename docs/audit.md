# Caption line audit

This feature was added after baseline `dd6c0c9`. It is an example selected by the builder. An independent unseen feature trial remains outstanding.

## Operate

1. In the chosen workspace, sign in as owner. Open **Change Center → Caption line audit** and choose **Enable**. Confirm the column limit from 8 to 64 with the owner key. Start with 20.
2. Choose **Check five editions**. The local worker processes one queued file pair per tick in each enabled workspace. It can run while the tab is closed if the host process stays awake. Click a flagged width to review the cue at its start time.
3. **Change limit** revises future checks. Already queued work keeps its frozen limit. Wait for that batch to finish, then queue the new check. Repeating the same generation, threshold, language, rule and source returns the existing jobs.
4. **Disable** pauses pending work. **Enable** resumes it. **Remove** cancels the queue and preserves previous results. **Reinstall** starts a fresh generation. A shared recall pauses work and blocks enabling and queuing. Local audit controls grant no publication, billing or provider access.

The results indicate potential crowding. Each line is normalized to NFC. Wide and full-width Unicode characters occupy two columns, nonspacing marks, enclosing marks and format controls occupy none, and other characters count once. A flag requires width strictly greater than the limit. This approximation cannot measure shaped fonts, ligatures, speech pacing or actual screen fit. Use the rendered cuts, technical checks and competent language reviewers before accepting an edition.

| Edition | Maximum estimated columns | Lines over 20 |
| --- | ---: | ---: |
| English | 25 | 9 |
| Korean | 27 | 8 |
| Vietnamese | 27 | 7 |
| Japanese | 24 | 4 |
| Hindi | 22 | 2 |

## Evidence and limits

Run `python -m unittest -v tests.test_audit` from the repository root. The suite uses temporary databases and five actual local JSON and VTT pairs. It checks jump offsets and column limits, duplicate suppression, a bounded pending batch, owner reauthentication, workspace isolation, invalid inputs, recall, interrupted transactions with a real subprocess exit and concurrent workers. The additive schema rehearsal upgrades a version 1 fixture with one complete and four pending jobs to version 2. Existing records retain their IDs and thresholds. Historical widths remain unknown where unmeasured. Unrecognized future versions are rejected. This does not demonstrate a production host or release upgrade.

`audit.py` uses a private SQLite file and serializes each file check inside one transaction. A crash before commit leaves the job queued. A missing, changed or mismatched caption becomes a failed record and other jobs continue. Inspect the trusted release and restore verified files before reinstalling. No automatic repair, external alerts or off-site replication are provided. Findings store source digests, offsets, line numbers and estimated widths without caption text. Local removal retains records in this example, so the feature accepts only the bundled samples. Do not import sensitive material. The latest twenty jobs and events are returned by the library. Editorial snapshots exclude this separate audit database. Recovery of audit records on another host remains unverified.
