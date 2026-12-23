BEGIN;

SET LOCAL lock_timeout = '5s';

ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen timestamptz;

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_orders_user ON orders (user_id);

ALTER TABLE orders
    ADD CONSTRAINT orders_user_fk FOREIGN KEY (user_id) REFERENCES users (id) NOT VALID;

COMMIT;
