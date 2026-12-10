# OUT-29 tests — Codex review 4 (verbatim)

Commit 283eefd. Codex CLI, read-only sandbox, 10 Dec 2026 (requested by Mike).

---

- **Review-3 #1: partially resolved; P1 remains.** B is now sendable, and own-owner versus forged-owner permission is covered. But the new test never enables A’s switch; the original A-on/B-off test still uses incomplete B. Applying A’s permission to an otherwise sendable, switched-off B remains untested. Use `seed_b(h)` without a switch in `test_run_due_sends_only_for_this_business`, enable A, and assert only A sends.
- **Review-3 #2: resolved.** B has qualifying history, A must receive `ActionRefused(404)`, B’s stage/settings remain unchanged, and B can promote itself.
- **Review-3 #3: resolved.** Regrant occurs during search; the message snapshot must match the replacement owner and grant timestamp.
- **Harness:** no additional definite defect identified by inspection, accounting for the builder’s OUT-11 sendability check. Pytest stopped at setup because the sandbox cannot write temporary files; runtime failure causes remain unverified.

**CHANGES REQUESTED.**
