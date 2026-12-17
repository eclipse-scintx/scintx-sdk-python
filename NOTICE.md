# Eclipse SCINTX Python SDK

## License

The Eclipse SCINTX Python SDK and all of its source code are made available
under the terms of the Eclipse Public License 2.0 (EPL-2.0), which is
available at https://www.eclipse.org/legal/epl-2.0/, or in the LICENSE file of
this repository.

SPDX-License-Identifier: EPL-2.0

## Notices

The SDK is part of Eclipse SCINTX (Supply Chain Intelligence Exchange):
https://projects.eclipse.org/projects/technology.scintx

The gateway it talks to is developed at https://github.com/eclipse-scintx/scintx.

## Third-party content

The SDK imports HTTPX under BSD-3-Clause. The wheel declares its dependency
and leaves installation to the package manager. See `DEPENDENCIES` in the
source distribution for the reference environment's resolved modules,
licenses and build tools. Other installations may resolve different versions.

## Development provenance

OpenAPI Generator 7.28.0 (Apache-2.0) renders the SCINTX gateway contract
using this SDK's templates. The CLI is a development tool. The input
digests are recorded in `codegen/inputs.sha256` in the source repository.
The SDK targets Eclipse SCINTX commit
`db4a774f411a93c08358ee10bc02ffe5f9503738`. Synthetic
test fixtures are in `tests/fixtures/m2`.

OpenAI Codex assisted with implementation, tests, and documentation.
