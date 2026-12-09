# The look file's base

`docs/cli-look.md` is the page of command-line rules every Poisson Labs tool keeps byte for byte.
Prove's copy was the canonical one until 0.7.0; from 0.7.0 it is the shared page itself, and what is
Prove's own, including its dated differences from the page, is in `docs/cli-look-notes.md`. The
tests in `tests/test_pf6_look.py` and `tests/test_look_amendments.py` hold the file to its sha256 and
to what it was made from, kept in this folder so the tests read nothing outside the repository.

- `bfe802d.md` is the file as the lab's tools shared it before Prove's copy became the canonical
  one, byte for byte (the name is the version it was taken from): 89 lines, sha256
  `af0bb656e8a955befbdcdc031cce7c78d62248cd3b90adebf1e63d837298ce79`.
- `changes.json` holds the three changes Prove made to it, each as the old text, which occurs
  exactly once in the base, and the new text: rule 10's dollars (two significant digits below
  $0.10), rule 16 replaced by the two renderings (plain is the contract, pretty is the standard
  look), and rule 15's options (the tool's own options before or after the verb, a verb's options
  after it). Rule 10's and rule 15's are in the shared page as made; rule 16 has grown since.
- `amendments.json` holds two later amendments, the static UI's type rule and the banner section,
  both in the shared page, and the two dated notes Prove's copy carried before 0.7.0 (a declared
  rate printed as written; rule 9's refusal document), which are now in `docs/cli-look-notes.md` in
  other words.

The shared page's sha256 is `fed12546b9c36d5dafaa7c75f33f81b025594a6aebd24a1a4d85e6533ecd358e`, 337
lines, 18,883 bytes.
