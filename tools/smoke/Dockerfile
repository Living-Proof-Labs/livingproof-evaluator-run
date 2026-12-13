# SPDX-License-Identifier: Apache-2.0
# The Run Integrity smoke image: the released Living Proof image, plus the pinned G1 wheel,
# this commit's candidate Run Integrity wheel and livingproof-verifier 13.0.0, which records the
# one named trial with its execution outcome and no trial count (#191). Build context: a folder holding g1/*.whl,
# candidate/ (the candidate distributions and their SHA256SUMS) and refresh_g1_runtime.py.
FROM ghcr.io/living-proof-labs/livingproof:12.2.0@sha256:897f580be7708dcad50b2cd0b8cfd57d2ef56f157de76417ef25f6f4a913beb3
COPY g1/ /tmp/smoke/g1/
COPY candidate/ /tmp/smoke/candidate/
COPY refresh_g1_runtime.py /tmp/smoke/
RUN set -eu \
 && (cd /tmp/smoke/candidate && sha256sum --strict --ignore-missing -c SHA256SUMS) \
 && pip install --no-deps --no-index /tmp/smoke/g1/*.whl \
 && python /tmp/smoke/refresh_g1_runtime.py keep > /tmp/smoke/keep.txt \
 && pip install --upgrade-strategy only-if-needed -c /tmp/smoke/keep.txt \
      /tmp/smoke/candidate/*.whl 'livingproof-verifier==13.0.0' \
 && pip check \
 && env -u LIVINGPROOF_UNITREE_G1_ROOT python /tmp/smoke/refresh_g1_runtime.py refresh "$LIVINGPROOF_UNITREE_G1_ROOT" \
 && rm -rf /tmp/smoke
