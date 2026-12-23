DELETE FROM sessions;
UPDATE users SET active = false;
DROP TABLE legacy_events;
GRANT ALL ON orders TO app;
