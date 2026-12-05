#!/bin/sh
set -eu

export PGPASSWORD=hotel

mkdir -p "$PGDATA"
chmod 700 "$PGDATA"

if [ ! -s "$PGDATA/PG_VERSION" ]; then
    until pg_isready -h db -p 5432 -U hotel; do
        sleep 1
    done

    pg_basebackup \
        -d "host=db port=5432 user=hotel password=hotel application_name=hotel_replica" \
        -D "$PGDATA" \
        -Fp -Xs -R
fi

exec postgres \
    -c max_prepared_transactions=100 -c hot_standby=on \
    -c listen_addresses='*'
