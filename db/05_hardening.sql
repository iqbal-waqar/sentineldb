-- SentinelDB, layer 3: extra locks on the assistant's sessions.
-- None of these replace the grants in 04_ai_reader.sql (a test proves the grants
-- alone refuse writes with these switched off). They cost nothing and add depth.
reset role;

alter role ai_reader set default_transaction_read_only = on;   -- every transaction starts read-only
alter role ai_reader set statement_timeout = '5s';              -- no ten-minute queries
alter role ai_reader set lock_timeout = '1s';
alter role ai_reader set idle_in_transaction_session_timeout = '30s';
alter role ai_reader set search_path = public;
alter role ai_reader set log_statement = 'all';                 -- Postgres logs every statement it runs
alter role ai_reader connection limit 20;
