# Contributing to the Eclipse SCINTX Python SDK

This SDK follows the contribution rules of the gateway repository. Read
[CONTRIBUTING.md in eclipse-scintx/scintx](https://github.com/eclipse-scintx/scintx/blob/main/CONTRIBUTING.md)
first for the Eclipse Contributor Agreement, AI disclosure, IP due
diligence and pull request review. Report issues in the
[gateway issue tracker](https://github.com/eclipse-scintx/scintx/issues).

## In this repository

- Start source and test files with the following two lines. Use the same header in shell scripts.
  Keep any shebang first. Preserve generation notices below the header.

  ```text
  # Copyright (c) 2026 Contributors to the Eclipse Foundation
  # SPDX-License-Identifier: EPL-2.0
  ```

- List each dependency and its license in [DEPENDENCIES](DEPENDENCIES)
  in the same change that adds it.
- Keep each commit focused, with a short imperative
  [Conventional Commit](https://www.conventionalcommits.org/) subject.
- Sign off every commit (`git commit -s`) and sign commits that target `main`
  (`-S`).
- Update [CHANGELOG.md](CHANGELOG.md), the README and the tests when the
  public API changes.

## Local checks

```sh
python -m pip install -e ".[test]"
python -m pytest
python scripts/build_dist.py
```

## Before contributing or distributing

- Review the generated diff against the pinned gateway document and check
  the source and licensing of any copied content. Review AI-assisted
  changes and disclose the assistance in the commit message.
- Resolve the dependencies for each supported Python version. Compare the
  direct and transitive runtime dependencies with `requirements.lock` and
  `DEPENDENCIES`. Check licenses, advisories and any changes in build tools.
- Inspect the source distribution and wheel for the license, notices and
  unexpected files. Record the applicable Eclipse IP reviews and resolve
  outstanding questions with the project before distribution.
