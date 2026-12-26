# Contributing

Thank you for helping improve skill-note-optimize.

1. Read [POSITIONING.md](POSITIONING.md) and [docs/ownership.md](docs/ownership.md) first.
2. A rule has one owner. Edit the owner file; replace paraphrases elsewhere with pointers.
3. After changes run:

   ```bash
   python3 -m unittest discover -s tests -v
   ./tools/note-kit audit
   ```

4. Record user-visible changes in CHANGELOG.md.
5. If you add a prompt file or load set, add it to docs/prompt-budget.json and run `note-kit audit`.
6. If you add a deterministic rule, name it in tools/validate.py, give it an objective failure
   predicate, and add a fixture or unit test. Taste belongs in advisory text, never a hard gate.
7. Never claim verification you did not perform. Use observed / verified / inferred / unverified.
