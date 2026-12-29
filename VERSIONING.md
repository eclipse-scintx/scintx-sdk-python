# SDK versioning and compatibility

The Java, TypeScript/Node.js and Python SDKs share one release number and
the same supported operations. The gateway has its own release cycle. You
can keep your installed SDK when a gateway upgrade preserves the operations,
responses and behavior your application uses.

Use the documented public client and result types. Generated operations and
wire models are internal. Installing or upgrading an SDK never requires
running the generator.

Each SDK reads its release number from package metadata. The sources are
`pyproject.toml` for Python, `pom.xml` for Java and `package.json` for
TypeScript. The exported version and the SDK's HTTP `User-Agent` use that
number. For npm, refresh the lockfile after changing the package version.

## Current support

| SDKs | Tested gateway baseline | HTTP API and payloads | Generation input |
| --- | --- | --- | --- |
| 0.0.1 | [milestone-2 at db4a774](https://github.com/eclipse-scintx/scintx/tree/db4a774f411a93c08358ee10bc02ffe5f9503738) | `/v1` submissions and reports, `schemaVersion: "1"` | OpenAPI document 0.0.1, OpenAPI 3.1.0 format |

CI tests two gateway revisions. The `native-reference` job runs the recorded
cases against `db4a774`. The `official-compose` job runs the packaged example
against the gateway's Compose environment at [`e3398d1`](https://github.com/eclipse-scintx/scintx/tree/e3398d1c2e1c63c383c04cc4ae1d3cf8ebcf0a3c).
The OpenAPI document at `e3398d1` is identical to the generation input.
`db4a774` predates that document.

The `db4a774` baseline supports submission, polling and stored aggregate and policy
reports. The SDKs use the gateway's default policy. Check the README for
runtime requirements, adapter limitations and examples. The tested revision
identifies a known working gateway. Clients do not require its exact Git hash.
The OpenAPI document's `info.version` identifies the contract revision. It
does not identify the gateway release. Check the table against your deployed
gateway before enabling new operations. Clients do not probe for a version.
They tolerate additional response fields while validating required values.
For interoperable counters use integer tokens from 0 to 9007199254740991.
Python and Java can retain larger integers in the wire representation.
JavaScript can accept an integral decimal such as `1.0` where Python and
Java expect an integer token. Non-finite values are rejected. Editing
returned data cannot change the SDK's private receipt.

Use the same model names across languages. For example, a `Submission`
contains provider reports, each with `CapabilityReport` and `CheckReport`
records. Python uses snake case for members. Java uses the `Exception`
suffix where Python and TypeScript use `Error`. If a submission might
have reached the gateway, catch `AmbiguousSubmissionException` in Java
or `AmbiguousSubmissionError` in Python and TypeScript. Check the outcome
before submitting again.

A request timeout affects one HTTP exchange. An expired polling deadline
raises `PollTimeoutException` in Java and `PollTimeoutError` in Python
and TypeScript. Recover the submission ID from the error. The last known
snapshot is available only if the client received one.

## When to upgrade

| Change | What an application should do |
| --- | --- |
| Gateway fix or provider update that preserves the contract | Keep the installed SDK. Review policy and provider changes that could affect results. |
| New optional field or operation | Upgrade to use the new SDK capability. Check its minimum gateway version first. Existing calls should keep working. |
| SDK fix | Apply the patch to receive the fix. Follow any applicable security advisory. |
| Incompatible SDK interface or gateway protocol | Follow the migration guide. Move to a compatible SDK before the gateway withdraws the API your application uses. |

Follow the [gateway compatibility rules](https://github.com/eclipse-scintx/scintx/blob/milestone-2/docs/RELEASE.md#1-versioning-and-compatibility).
Removing fields, changing their types or changing status or verdict semantics
requires a new API path and payload schema version. A new response value can
also break existing code. Polling stops on an unknown state. Never interpret
an unfamiliar verdict or unavailable evidence as a successful evaluation.

## Choosing an SDK version

Use [Semantic Versioning](https://semver.org/spec/v2.0.0.html). After 1.0,
use a patch for compatible fixes, a minor release for compatible additions
or deprecations, and a major release for breaking public API or behavior
changes. Before 1.0, keep patches compatible and use a minor release for
features or breaking changes. Until 1.0, pin the minor series in consumer
dependencies (for example, `>=0.0.1,<0.1.0` where supported).
Document breaking changes and migration steps
in the changelog. Use the largest required increment across all three SDKs,
including a fix specific to one language. Never replace a published artifact.

For example, after 0.0.1 ships, a compatible Java fix would make all three
SDKs 0.0.2. A new SDK operation would make the next release 0.1.0. Neither
change requires a matching gateway release number.

## Maintaining a release

1. Compare the proposed contract with the last supported one. Review request
   and response compatibility, including required fields, status transitions,
   default behavior and policy outcomes.
2. For a contract or generator change, pin the inputs in
   [codegen/inputs.sha256](codegen/inputs.sha256), review the
   [generator configuration](openapi-generator.json) and templates, then
   regenerate and review all three clients. The document version, format
   version and generator version are independent of package versions.
   Regeneration alone does not require publishing a package.
3. Test the previous SDK against the proposed gateway and the proposed SDK
   against each supported gateway, where available. Record tested versions,
   feature minimums and limitations. Verify equivalent behavior across all
   three languages, including failures.
4. For an SDK release, update the package versions, changelogs and support
   table together. Label prereleases, review the packages and publish the
   same release number to each language's package registry.
