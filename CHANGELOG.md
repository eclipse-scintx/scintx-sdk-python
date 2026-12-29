# Changelog

## 0.0.1

- Generate the internal API client and models with OpenAPI Generator 7.28.0.
  See [SDK versioning and compatibility](VERSIONING.md) for upgrade guidance.
- Submit package URLs, digests and file uploads. Require HTTP 202 and a
  valid receipt. Use its ID for reads and retain `Location` as metadata.
- Fetch status, provider evidence and the gateway's stored policy report.
  Expose the submission reason, provider counts, verdict, evidence status,
  unresolved rules, violations and annotations. Reject a stored policy
  report that conflicts with the creation receipt.
- Require HTTPS for bearer tokens by default. Reject empty tokens and
  redirects. Retry eligible reads within the request budget and send each
  submission once. Distinguish uncertain acceptance from a rejected request.
- Use `ArtifactInput` for submissions and `Artifact` for returned data.
  Read `Submission`, `AggregateReport` and `PolicyReport` directly or
  parse saved responses. Distinguish transport failures from HTTP errors.
- Copy saved responses during parsing so later edits cannot change a
  validated submission or report, including its extension fields.
- Preserve the cause when an upload source fails. Treat an interrupted
  POST as uncertain when the transport cannot establish whether it was sent.
- Apply the earlier request or assessment deadline, including upload preparation.
- Allow a separate upload timeout. Limit responses to 16 MiB and error
  details to 8 KiB. Report the package version in the HTTP `User-Agent`.
- Resume polling from a saved ID and run or evaluate an assessment under
  one deadline. Distinguish request timeouts from an expired wait,
  even when a resumed wait expires before its first response.
- Retain the accepted ID and last validated snapshot on workflow failures.
  Reject inconsistent embedded and fetched policy reports.
- Validate probe fields, artifact shape and submission lifecycle constraints.
  Preserve the bound ID on resumed waits. Keep bounded error details and
  individual check findings. Reject ambiguous inputs and non-finite numbers.
- Print each check's status and findings in the assessment example.
- Exercise the packaged client against the pinned gateway with recorded
  provider responses. Cover successful, partial and failed submissions.
