# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0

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
        verdict = report.provider_verdict
        print(report.provider, verdict if verdict is not None else "(none)")
    print(result.verdict, result.policy_report.evidence_status)
