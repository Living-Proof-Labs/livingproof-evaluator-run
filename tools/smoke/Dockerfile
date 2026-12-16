# SPDX-License-Identifier: Apache-2.0
# Test this Run Integrity wheel with the released image's complete robot/simulator stack.
# Build context: the candidate distributions, their SHA256SUMS, and the constraints helper.
FROM ghcr.io/living-proof-labs/livingproof:17.0.15@sha256:4b5949e7a7eb0ace647796eceda8d65dc02d8904ae35735c16c785d55bd288bc
COPY candidate/ /tmp/smoke/candidate/
COPY runtime_constraints.py /tmp/smoke/
RUN set -eu \
 && (cd /tmp/smoke/candidate && sha256sum --strict --ignore-missing -c SHA256SUMS) \
 && python /tmp/smoke/runtime_constraints.py keep > /tmp/smoke/keep.txt \
 && pip install --upgrade-strategy only-if-needed -c /tmp/smoke/keep.txt \
      /tmp/smoke/candidate/*.whl \
 && pip check \
 && rm -rf /tmp/smoke
