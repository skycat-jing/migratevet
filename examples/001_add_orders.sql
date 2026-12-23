-- add orders table and a column to users
CREATE TABLE orders (
    id serial PRIMARY KEY,
    user_id integer NOT NULL,
    total numeric(10, 2) NOT NULL DEFAULT 0
);

ALTER TABLE users ADD COLUMN last_seen timestamptz NOT NULL DEFAULT now();

CREATE INDEX idx_orders_user ON orders (user_id);

ALTER TABLE orders ADD CONSTRAINT orders_user_fk
    FOREIGN KEY (user_id) REFERENCES users (id);
