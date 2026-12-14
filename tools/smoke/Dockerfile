# SPDX-License-Identifier: Apache-2.0
# Test this Run Integrity wheel with the released image's complete robot/simulator stack.
# Build context: the candidate distributions, their SHA256SUMS, and the constraints helper.
FROM ghcr.io/living-proof-labs/livingproof:16.0.1@sha256:42304982f6abb052d5f43028169a091fd51fa48905b09de9cc82d7489e7aad43
COPY candidate/ /tmp/smoke/candidate/
COPY runtime_constraints.py /tmp/smoke/
RUN set -eu \
 && (cd /tmp/smoke/candidate && sha256sum --strict --ignore-missing -c SHA256SUMS) \
 && python /tmp/smoke/runtime_constraints.py keep > /tmp/smoke/keep.txt \
 && pip install --upgrade-strategy only-if-needed -c /tmp/smoke/keep.txt \
      /tmp/smoke/candidate/*.whl \
 && pip check \
 && rm -rf /tmp/smoke
