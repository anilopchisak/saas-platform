#!/bin/sh
set -eu

create_service_database() {
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
        -v service="$1" -v database="$2" -v password="$3" <<'SQL'
CREATE ROLE :"service" LOGIN PASSWORD :'password';
CREATE DATABASE :"database" OWNER :"service";
REVOKE CONNECT ON DATABASE :"database" FROM PUBLIC;
SQL
}

create_service_database tenants tenants_db "$TENANTS_PASSWORD"
create_service_database subscriptions subscriptions_db "$SUBSCRIPTIONS_PASSWORD"
create_service_database usage usage_db "$USAGE_PASSWORD"
