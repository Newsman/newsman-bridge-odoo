#!/usr/bin/env bash
# Runs the tests of the Odoo addon on a NEW database, in Docker.
#
#     tools/verify_odoo.sh 19          # Odoo 18, 19 or 20
#
# Needs the image newsman-bridge-odoo-<series>: the official odoo:<series> image with the SDK
# installed in its Python. Make it once with:
#
#     git clone https://github.com/Newsman/newsman-sdk-python ../newsman-sdk-python
#     uv build --wheel --out-dir /tmp/newsman-wheel ../newsman-sdk-python
#     printf 'FROM odoo:%s\nUSER root\nCOPY *.whl /tmp/\nRUN pip install --break-system-packages /tmp/*.whl\nUSER odoo\n' 19 \
#       | docker build -t newsman-bridge-odoo-19 -f - /tmp/newsman-wheel
#
# Everything it starts (a network, a PostgreSQL container) is removed at the end.
set -euo pipefail

series="${1:?Give the Odoo series: 18, 19 or 20}"
root="$(cd "$(dirname "$0")/.." && pwd)"
name="newsman-verify-odoo-${series}"

cleanup() {
    docker rm -f "${name}-db" >/dev/null 2>&1 || true
    docker network rm "${name}" >/dev/null 2>&1 || true
}
trap cleanup EXIT
cleanup

docker network create "${name}" >/dev/null
docker run -d --name "${name}-db" --network "${name}" \
    -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=postgres \
    postgres:18 >/dev/null
until docker exec "${name}-db" pg_isready -U odoo >/dev/null 2>&1; do sleep 1; done

# The entry point of the odoo image reads the database server from HOST, USER and PASSWORD.
docker run --rm --network "${name}" \
    -e HOST="${name}-db" -e USER=odoo -e PASSWORD=odoo \
    -v "${root}:/mnt/extra-addons:ro" \
    "newsman-bridge-odoo-${series}" \
    odoo -d verify \
    -i sale_management,website_sale,newsman_connector \
    --test-enable \
    --test-tags /newsman_connector,/newsman_connector_sale,/newsman_connector_website \
    --stop-after-init --log-level=test 2>&1 \
    | grep -E "odoo.tests.(result|stats)|ERROR|FAIL|Traceback" \
    || true
