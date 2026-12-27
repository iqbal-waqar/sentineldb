#!/bin/sh
# Docker only: set the login passwords from the environment, so no password is
# written in the SQL files. Runs after the .sql files (alphabetical order).
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v ai_pw="${AI_READER_PASSWORD:-ai_reader_change_me}" \
     -v app_pw="${SENTINEL_APP_PASSWORD:-sentinel_app_change_me}" \
     -v erp_pw="${ERP_APP_PASSWORD:-erp_app}" <<-'EOSQL'
    alter role ai_reader password :'ai_pw';
    alter role sentinel_app password :'app_pw';
    alter role erp_app password :'erp_pw';
EOSQL
