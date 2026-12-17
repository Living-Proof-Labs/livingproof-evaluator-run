# SPDX-License-Identifier: Apache-2.0
# Test this Run Integrity wheel with the released image's complete robot/simulator stack.
# Build context: the candidate distributions, their SHA256SUMS, and the constraints helper.
FROM ghcr.io/living-proof-labs/livingproof:17.1.0@sha256:42eaf22f569618ebf239dad90c9a0c9b9069c1998a5708370a65f874de4bbbd3
COPY candidate/ /tmp/smoke/candidate/
COPY runtime_constraints.py /tmp/smoke/
RUN set -eu \
 && (cd /tmp/smoke/candidate && sha256sum --strict --ignore-missing -c SHA256SUMS) \
 && python /tmp/smoke/runtime_constraints.py keep > /tmp/smoke/keep.txt \
 && pip install --upgrade-strategy only-if-needed -c /tmp/smoke/keep.txt \
      /tmp/smoke/candidate/*.whl \
 && pip check \
 && rm -rf /tmp/smoke
