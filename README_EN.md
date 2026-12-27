# skill-note-optimize

Turn existing learning notes into material the reader can actually use: audit only, rewrite from
the original, review and redraw figures, assemble, validate and verify delivery.

**North star:** after reading, the reader can complete the task under the stated conditions.
The depth axis is **learning effectiveness (task completion)**, not word count, prettiness or coverage.
See [POSITIONING.md](POSITIONING.md) (Chinese).

## 30-second quick start

```bash
./tools/note-kit where
./tools/note-kit extract fixtures/git-notes-clean/notes.md -o demo-work
./tools/note-kit chunk demo-work
./tools/note-kit assemble demo-work -o demo-out
./tools/note-kit validate demo-out/notes.md -o demo-out/validate.json --strict
./tools/note-kit gate demo-out/notes.md --report demo-out/validate.json --strict
./tools/note-kit status demo-work --out demo-out
```

This clean path exits 0. To see the gate catch a real problem, run the intentionally broken fixture:

```bash
./tools/note-kit extract fixtures/git-notes-broken/notes.md -o work
./tools/note-kit chunk work
./tools/note-kit assemble work -o notes-v2
./tools/note-kit validate notes-v2/notes.md -o notes-v2/validate.json
# expected exit code: 1 — R-UNSAFE-CLAIM
```

Scripts parse, split, measure figures, assemble and validate. They do not call a model. Content
revision happens between chunk and assemble, as described below.

## Entry points

| Need | Use |
|---|---|
| A host that supports Agent Skills | `SKILL.md` — the **single entry**; the old note-intake / note-rubric / note-figure / note-verify skill files are now its references |
| Chat only | Copy [prompts/00-all-in-one.md](prompts/00-all-in-one.md) and attach the note plus your goal |
| Check Markdown | `./tools/note-kit validate FILE.md -o report.json [--strict]` |
| See progress | `./tools/note-kit status work --out notes-v2` (writes `work/state.json`) |
| Audit the prompts themselves | `./tools/note-kit audit` |

## Workflow (8 steps)

1. **Intake** — `note-kit extract original.md -o work`; read `work/intake.json` limitations and
   `work/outline.json`. Read `references/intake.md` for long/multi-file/HTML/DOCX/PPTX/PDF/image inputs.
2. **Chunk** — `note-kit chunk work [--type …]`; read `chunk_plan.json`.
3. **Outline review** — follow `prompts/01-outline-audit.md`; write `outline_report.json` only when
   reorder/add/delete is needed. Every original ID appears once.
4. **Rewrite** — follow `prompts/02-unit-rewrite.md` and `templates/rewrite-playbook.md`. For every
   unit save **both** `work/rewrite/<unit_id>.md` and `work/report/<unit_id>.json` (evidence ledger),
   then run `note-kit reports work`.
5. **Figures** — `note-kit figures work --verbose`; review with `prompts/03-figure-review.md`. To redraw:
   `note-kit themes work/themes`, write HTML under `work/html/`, then `note-kit render work/html -o work/figures`.
6. **Assemble** — `note-kit assemble work -o notes-v2` writes atomically; the previous output is kept
   in `notes-v2.prev/`; `manifest.json` records `notes_sha256` and input hashes.
7. **Validate + gate** — `note-kit validate notes-v2/notes.md -o notes-v2/validate.json [--strict]`
   then `note-kit gate notes-v2/notes.md --report notes-v2/validate.json [--strict]`. The report has
   `target_sha256`; an old report, wrong fingerprint or missing manifest makes the gate fail.
8. **Verify delivery** — `references/verify.md`, `prompts/04-novice-test.md`,
   `templates/audit-report-template.md`: first run a zero-background, page-by-page readability review
   (every unexplained key, variable, option and symbol), then the isolated task test. Report the two
   evidence layers, observed/verified/inferred and unverified items separately.

> Non-zero exit is never success. Fix the shallowest owning layer, at most 2 rounds (3 for figures).
> Anything you did not verify is marked "unverified".

## The evidence ledger (`work/report/<unit_id>.json`)

```json
{
  "schema_version": 1,
  "unit_id": "u-01-01",
  "note_type": "reference",
  "actions": ["rewrite"],
  "fixed_errors": [{
    "severity": "P0",
    "evidence": "original sentence",
    "source": "official doc URL / version / date",
    "status": "verified",
    "now": "revised sentence"
  }],
  "removed": [{"what": "…", "why": "…"}],
  "added": [{"what": "…", "why": "…"}],
  "unverified": [{"claim": "…", "why": "…"}]
}
```

`status` is one of `observed | verified | inferred | unverified`. `verified` requires a non-empty source.
See [schemas/unit-report.schema.json](schemas/unit-report.schema.json) and
[templates/unit-report-template.json](templates/unit-report-template.json).

## Validation and gate exit codes

| Mode | Returns 1 when |
|---|---|
| `validate` default | any P0 or P1 |
| `validate --strict` | any P0, P1 or P2 |
| `gate` | missing / stale report, fingerprint mismatch, manifest mismatch, any P0–P1 |
| `gate --strict` | the above plus P2 > 0 |

`validate` reports include `schema_version`, `ruleset_version`, `target_sha256`, `file_sha256`,
`generated_at`, `strict`, `severity`, `issues`. `--no-fingerprint` is diagnostic only.

`C-CODE-TERM-REVIEW` is a P3 candidate hint: for explicitly tagged config/CLI fences (YAML, JSON,
TOML, INI, Dockerfile, HCL, shell, etc.) it lists keys, options, variables, enum-like values and
`$$`/placeholders absent from prose. It never scans Java/Python source and cannot judge explanation
quality; review each item manually. The zero-background review procedure is in
[the reader-test prompt](prompts/04-novice-test.md).

`S-NUM-PARENT`/`S-NUM-PREAMBLE` (P2) catch mismatched parent/child numbers and procedural
content left unnumbered before the first numbered subsection. `C-PARA-LONG`/`C-SENT-LONG`/`T-LONG`
are only length hints (P3): review redundancy and wordiness through the reader test; a green gate
does not prove concise, beginner-friendly prose.

## Design and boundaries

- [POSITIONING.md](POSITIONING.md) — north star, design principles, non-goals, not-for scenarios, admission test.
- [rubric/gate.md](rubric/gate.md) — the single owner of acceptance criteria and severity.
- [docs/ownership.md](docs/ownership.md) — rule owners, load sets, prompt layering and budgets.
- [docs/prompt-budget.json](docs/prompt-budget.json) — per-file token budgets used by `note-kit audit`.

Not for: summarization only, translation only, cosmetics only, "verification" with no source, or
professional advice that requires a licensed expert.

## Development

```bash
python3 -m unittest discover -s tests -v
./tools/note-kit audit
```

Windows note: `tools/note-kit` is a bash launcher. Use `python tools/note_kit.py <subcommand>`.

Version 2.0.0 (2026-12-26). Changes: [CHANGELOG.md](CHANGELOG.md). License: MIT.
