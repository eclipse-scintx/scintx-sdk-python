# Eclipse SCINTX Python SDK

Submit artifacts to the SCINTX gateway, read submission status and provider
results, and retrieve the gateway's policy report.

SDK version `0.0.1` requires Python 3.11 or later.
The standalone reference tests use the gateway's [`milestone-2` branch at `db4a774`](https://github.com/eclipse-scintx/scintx/tree/db4a774f411a93c08358ee10bc02ffe5f9503738),
which stores a policy verdict and its evidence for each terminal submission.
The `native-reference` CI job runs them. The `official-compose` job runs the
packaged example against the gateway's Compose environment at [`e3398d1`](https://github.com/eclipse-scintx/scintx/tree/e3398d1c2e1c63c383c04cc4ae1d3cf8ebcf0a3c),
whose OpenAPI document is the one this SDK is generated from.
Each registry maps the verdict, evidence status and rule IDs to its own
publication procedure.

See [SDK versioning and compatibility](VERSIONING.md) for upgrade guidance.

## Build and test

```sh
python -m venv .venv
# Activate the virtual environment, then run:
python -m pip install -e ".[test]"
python -m pytest
python scripts/build_dist.py
```

The build script writes the source distribution and a wheel built from it to
`dist/`. For byte-for-byte comparisons, use the same source files, platform
and Python, build and setuptools versions. The script sets the archive
timestamp to 1980-01-01 UTC unless you set `SOURCE_DATE_EPOCH` to a different
Unix timestamp supported by both ZIP and gzip.

The local distribution is `eclipse-scintx-sdk`. Import it as `scintx`.
The package accepts HTTPX releases from 0.28.1 up to, but excluding, 0.29.
To reproduce the reference environment, install with
`python -m pip install -c requirements.lock -e ".[test]"`.

## Evaluate a package

Set `SCINTX_BASE_URL` to your gateway URL. If the gateway requires authentication,
set `SCINTX_TOKEN` to its bearer token. The example submits a package URL, waits
for a terminal state and fetches the stored policy report.

Bearer tokens require HTTPS by default, including on loopback. For a
local test with a synthetic token and a trusted HTTP endpoint, the
example opts in only when `SCINTX_ALLOW_INSECURE_HTTP=true`. This sends
the token in cleartext. Keep the option disabled for real credentials.
For an unauthenticated gateway, unset `SCINTX_TOKEN`. An empty token is invalid.

Run this example with the installed package using `python examples/assess.py`.

```python
import os

from scintx import ScintxClient

with ScintxClient(
    os.environ["SCINTX_BASE_URL"],
    token=os.getenv("SCINTX_TOKEN"),
    allow_insecure_http=os.getenv("SCINTX_ALLOW_INSECURE_HTTP") == "true",
) as client:
    result = client.assessments.evaluate({"purl": "pkg:npm/lodash@4.17.20"})
    print(result.submission.id, result.submission.status)
    for report in result.submission.reports:
        for capability, coverage in sorted(report.capabilities.items()):
            for name, check in sorted(coverage.checks.items()):
                count = len(check.findings)
                print(f"{report.provider} {capability}/{name} {check.status} {count}")
                for finding in check.findings:
                    print(f"  {finding.id} {finding.severity}")
    print(result.verdict, result.policy_report.evidence_status)
```

For each check, the example prints its status and number of findings,
followed by the ID and severity of each finding. With the gateway's
recorded provider responses, the output ends with:

```text
osv threats/malware evaluated 0
osv vulnerabilities/known-vulnerabilities evaluated 1
  GHSA-35jh-r3h4-6jhm high
ossindex vulnerabilities/known-vulnerabilities evaluated 1
  CVE-2021-23337 high
satisfied complete
```

Read the status and verdict separately. A completed scan can violate policy.
The reference providers accept package URLs. A digest or file upload can reach
a failed terminal state with unavailable evidence when no adapter supports it.

The gateway at the [integration baseline](VERSIONING.md) records a policy ID
and version at acceptance. A catalog change before a restart or an exhausted
attempt limit can lead to evaluation with different rules. Preserve the
returned report for auditing and keep policy definitions stable while jobs
are queued. The recorded reference alone cannot prove which rules ran.

A failed submission can contain error reports for providers that could
not evaluate the artifact. Inspect the processing reason, check outcomes,
evidence status and policy verdict separately. Run durations at this
baseline include queue and retry time. Upload filenames can occupy up to
255 UTF-8 bytes after escaping. Media types can occupy up to 128 bytes.

## Resume a submission

A creation receipt must contain `submission-` followed by 32 lowercase
hexadecimal digits. Treat an invalid receipt as an uncertain outcome and
reconcile it before submitting again.

To separate submission from polling, save the ID returned by
`client.submissions.create({"purl": "pkg:npm/left-pad@1.3.0"}).id`.
After a restart, use a configured client and the saved ID (`saved_id`) to
read the existing job. The aggregate report records provider selection, runs
and normalized results. The policy report explains the verdict.

```python
job = client.submissions.get(saved_id)
snapshot = job.wait_for_completion()
evidence = job.fetch_aggregate_report()
policy = job.fetch_policy_report()
print(snapshot.id, len(evidence.provider_reports), policy.policy_verdict)
```

Use `Submission.parse(document)` to validate a saved submission. For stored
reports, use `AggregateReport.parse(document, saved_id)` or
`PolicyReport.parse(document, saved_id)`. Each result retains the original
JSON fields for dictionary access. `snapshot.reports_for("osv")` selects a
provider's reports. Each `AttributedFinding` in `snapshot.findings()` pairs
the finding with its `AttributedCheck`, including the provider and run ID.

A create succeeds only with HTTP 202 and a valid submission body. The
body supplies the ID for all subsequent reads. The optional `handle.location`
records the response header as metadata. The SDK never follows that header,
compares it with the body or uses it to recover an ID.

Once a complete receipt is validated, a direct `create()` returns the handle
even if cancellation or timeout races with the final byte. An assessment
can still stop with the receipt attached to its error.

If creation raises `AmbiguousSubmissionError`, the gateway may already
have accepted the artifact and the SDK has no recovery ID. Investigate
before submitting the same artifact again, since a retry creates a separate job.
An interrupted upload or response can leave the outcome uncertain.

When the creation receipt already has a terminal status, the original
handle checks the stored policy report against the receipt's summary and
any embedded report. A conflict raises a protocol error. A handle rebuilt
from the ID alone has no receipt to compare.

The SDK uses the gateway's default policy. When fetching an aggregate report
before completion, expect HTTP 409. An unknown submission returns HTTP 404.
`fetch_policy_report()` raises `PolicyReportPendingError` on 409. Its
`retry_after_seconds` accepts an HTTP date or up to six decimal digits
and defaults to one second when the hint is missing or invalid.

Parsers copy saved JSON, including nested extension fields. Editing the
original input cannot change a validated submission or report.

A failure reading the upload stream raises `UploadSourceError`.
Catch it separately from `GatewayError` and inspect `__cause__` for
the original failure. The SDK never replays the upload.

HTTPX can identify a connect or pool timeout before transmission.
A confirmed connect timeout uses `RequestTimeoutError` for the request.
If the transport cannot tell whether a POST was sent, expect
`AmbiguousSubmissionError` even if the connection appeared to stall.
When both budgets expire, the earlier deadline applies, including time
spent preparing an upload. The assessment deadline wins an exact tie.

## Recover from a failed assessment

Handle `AmbiguousSubmissionError` first. The gateway may have
accepted the job, so never resubmit automatically. Catch `GatewayError`
for HTTP rejections, connection failures, protocol errors, unsupported states,
uncertain submissions, polling deadlines and pending policy reports.
Handle `RequestTimeoutError` and caller cancellation separately.

A local timeout stops the wait. The gateway can still finish the job.
After acceptance, a failed `run()` or `evaluate()` preserves `submission_id`
and the last validated snapshot in `submission` on SDK errors.
Resume with `client.submissions.get(error.submission_id)`. For HTTP errors,
`HttpStatusError` also carries the status and problem document. A connection
failure raises `TransportError`, a subclass of `httpx.RequestError`. Its
`request` records the method and URL without the original headers or body.
The original exception is available through `__cause__`. An assessment
compares the fetched policy with any embedded report and raises
`ProtocolError` on disagreement. A completion callback runs synchronously
after success. Its own exceptions propagate unchanged.
If the deadline expires before notification, the callback does not run.
Check `error.submission` for a validated terminal result before resuming.

## Request limits

- Set `timeout` in seconds on `ScintxClient` for the request and its retries.
  The default is 10 seconds. Set `upload_timeout` separately for slower
  uploads. It defaults to `timeout`. Use bytes, a `Path` or an open binary
  stream. The caller owns a supplied stream.
- A wait or assessment defaults to `deadline_seconds=30`. An assessment
  shares this budget across creation, polling and policy reads. The shorter
  limit applies. `RequestTimeoutError` signals a request timeout and
  `PollTimeoutError` signals the overall deadline. Direct creation and
  fetches use the client's request limits. The SDK checks cancellation
  and time between reads, upload chunks and retry waits. A blocking synchronous
  I/O operation can delay detection until it returns or times out.
- GET requests can retry transport failures and HTTP 429, 502, 503 or 504
  twice by default. Redirects are disabled. The SDK never retries a POST.
  A connection refusal, DNS failure or TLS handshake failure before sending
  raises `TransportError`. A connect or pool timeout uses the applicable
  timeout error. A lost response or HTTP 500, 502 or 504 can leave acceptance
  uncertain.
- Success responses are limited to 16 MiB. A malformed or oversized error
  document above the 8 KiB diagnostic limit yields `http_error` with the
  HTTP status. The default HTTPX client honors environment proxy and CA
  settings. Supply an `httpx.Client(trust_env=False)` through `http_client`
  to disable those settings and close the supplied client yourself.

### Reader and recovery guarantees

Polling starts at 150 ms and backs off to a maximum of 2 seconds.
The default request timeout is 10 seconds, including up to two GET retries.
Uploads inherit that timeout. The default assessment deadline is 30 seconds.
A retry hint must be one to six decimal digits or a canonical GMT date
such as `Sun, 06 Nov 1994 08:49:37 GMT`. If the next delay cannot fit,
the original GET failure is returned. Creation is never retried.

A failed wait preserves the known submission ID even before the first read.
After a successful observation, the last validated snapshot is also available.
An error without a usable problem title receives `http_error` and the HTTP
status. Nonempty UTF-8 text up to 8 KiB is retained as `detail`. Treat it as
untrusted and potentially sensitive. Oversized diagnostics are discarded.

Responses must contain valid UTF-8 JSON and the required fields. Health
requires string values for `status`, `instanceId` and `version`. Readiness
requires the first two. Active submissions cannot carry terminal fields.
New fields and unfamiliar enum values are preserved. Individual checks
retain their reported findings. Only evaluated checks contribute to
aggregate findings and severity counts.

Edits to a returned snapshot cannot change subsequent SDK decisions.
Python exposes mutable dictionaries and retains arbitrary-precision integers.
Pass the artifact directly to `submissions.create`. The SDK builds the request body.

## Verify the generated client

The generated client and models are included in the SDK. Only contributors
regenerating them need Python 3.11+, Bash, JDK 17, and the
[OpenAPI Generator CLI 7.28.0 JAR](https://repo.maven.apache.org/maven2/org/openapitools/openapi-generator-cli/7.28.0/openapi-generator-cli-7.28.0.jar).

Export `OPENAPI_GENERATOR_JAR` with the path to the downloaded JAR.
This checkout includes an [offline copy](codegen/scintx.openapi.json) of the
[gateway OpenAPI document](https://github.com/eclipse-scintx/scintx/blob/d0db614dd5c40ddfadb150d195b8b35d024b30c2/openapi/scintx.openapi.json)
under EPL-2.0. The integration baseline predates that document.

```sh
bash scripts/generate.sh --spec codegen/scintx.openapi.json --check
bash tests/codegen/check-models.sh codegen/scintx.openapi.json .
```

The last command tests the model checker against the generated output.
The generator verifies [both checksums](codegen/inputs.sha256) and runs the
[configured generator](openapi-generator.json) with the SDK's
[templates](codegen/). Omit `--check` to update the generated sources.
Use `--output-dir DIR` to write or check a separate tree. Edit the templates
or contract to change generated code.

Generation checks the declared Python models, field types and schema version
constants against the pinned document before installing either file. The
codegen tests also regenerate the models with the schema version constants
switched between typed and untyped forms.

At runtime, readers validate the known fields and keep additional fields
and unfamiliar enum strings. An unfamiliar submission state stops polling.

## Reference integration

Run `bash tests/reference/run-integration.sh` to build the pinned gateway with
Go and exercise the packaged SDK against recorded provider responses. The
script requires Git, Python with `venv` and the SDK build tools. It installs
the SDK in a fresh virtual environment for each run.

[Eclipse contribution guide](CONTRIBUTING.md) | [EPL-2.0 license](LICENSE)
