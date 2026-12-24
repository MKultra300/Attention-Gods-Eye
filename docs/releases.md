# Offline release rehearsal

Run from the project root on Linux with Python 3.11+ and OpenSSL 3 supporting Ed25519 at `/usr/bin/openssl`.

```sh
python release.py rehearse
python -m unittest -v tests.test_release
```

The CLI creates disposable SQLite databases, fixture data and two temporary signing identities. It prints JSON and removes the temporary directory on normal exit. It never touches the running desk, accepts an external package, executes a package script, installs an update, contacts a service or dispatches a job.

## What the checks exercise

| Failure or transition | Required outcome in the fixture |
| --- | --- |
| Altered payload, altered metadata, wrong signer, swapped signer roles | Verify Ed25519 against the key assigned to that role and compare the SHA-256 payload digest before staging. Reject any mismatch. |
| Obsolete version, incompatible base, schema or runtime, unauthorized scope | Keep the active slot unchanged. Require a strictly newer version than every previously staged candidate, including rolled-back ones. |
| Missing, expired, modified, context-mismatched or replayed proof | Reopen the local decision. A run ID can authorize one staging attempt. Context change or expiry also reopens accepted fixture evidence. |
| Safety, quality, latency or cost gate missing or failed | Refuse staging. Test gate values are synthetic booleans. The CLI cannot determine real release quality or financial impact. |
| Migration from schema 1 to 2, then a patch on schema 2 | Copy the original database into a candidate slot. Preserve record titles, review flags, queued jobs, unknown attempts and public post IDs. Revoke the obsolete grant before copying. |
| Record loss, job mutation or resurrected grant | Reject the staged copy before switching. Keep the original data with privileges revoked. |
| Broken preview or interrupted probation | Reopen the controller independently of the preview. Restore the prior slot only when the known record and job state still matches. Keep the version floor and consumed proof IDs. |
| Ambiguous write after switching | Isolate the candidate, block upgrades and preserve uncertainty. Reverting could replay a post. Real recovery requires independent reconciliation of both slots and external receipts. |

The rehearsal verifies a signed declaration binding release metadata, artifact, configuration, policy, inputs, model, environment, tests and expectations. These latter values stand for test fixtures. Production evidence would require digests of the actual frozen inputs. Run IDs, expiry and version floors persist only within the temporary lab. The system trusts the host clock. Its controller is a separate database and recovery function in one process. Broken-interface and ambiguous-write faults are injected. An independent service recovering a real deployed interface at the same address remains unverified.

## Review boundary

The same builder can edit these tests and generate both fixture signatures. A successful run always leaves independent review pending and publishing disabled. For independent assessment, a reviewer must own the expected outcomes and signing service outside the builder's access, obtain a clean checkout of the candidate revision, verify the artifact and environment, run protected tests, and sign evidence bound to the actual revision and inputs. Reassess affected decisions on any binding change. A twenty-case matched comparison, operating thresholds and human review need separate evidence.

The exercise covers selected integrity and freshness checks. [The Update Framework](https://theupdateframework.github.io/specification/latest/) also requires a trusted metadata chain and client update workflow with roles, key thresholds, root rotation, timestamp and snapshot checks, and consistent target metadata. This fixture lacks those production trust and distribution mechanisms. [SLSA](https://slsa.dev/spec/) addresses supply-chain integrity including build provenance and trusted builders. A local signature on a synthetic gate result establishes neither provenance for a real artifact nor a SLSA level.
