## Linked issue

<!-- Use `Closes #N` to close the issue on merge, or `Refs #N` to reference it without closing. Replace N with the real issue number. -->

Closes #

## Summary

<!-- What changes and why, in 2-5 sentences. Name the branch (off `main`) and the linked issue above. -->

## Verification

<!-- Exact commands run and their results, e.g. `make check`, `python3 -m unittest discover -s tools/tests -v`, `git diff --check`. Paste the outcome, do not summarise from memory. -->

## Checklist

- [ ] Bilingual twins updated if human-facing docs changed (every `.en.md` has its `.fr.md` twin)
- [ ] `make check` run locally and passing
- [ ] Evidence is append-only: no existing `results/raw/` run edited, renamed, or deleted
- [ ] No secrets, `config.xml`, ISO, qcow2, or other forbidden artefacts committed
- [ ] Branch created off `main`; this change goes through a pull request only (no direct pushes to `main`)
- [ ] PR size ≤500 changed lines (additions+deletions, all files including binary), ideally ≤300, one concern / one leaf issue
- [ ] Linked issue(s) (`Closes`/`Refs #N`) carry `status:ready` and satisfy their completeness checklist
- [ ] Critical/Major CodeRabbit findings resolved; minor/architecture findings recorded in a review-debt issue (link: )
- [ ] Review rounds ≤3 or documented override per CONTRIBUTING
