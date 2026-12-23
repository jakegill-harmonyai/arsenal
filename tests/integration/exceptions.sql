-- Disposable source application. Expose submitted rows only.
CREATE TABLE exceptions (id text PRIMARY KEY, status text, shift text, notes text);
INSERT INTO exceptions VALUES ('E1','open','A','private'),('E2','resolved','A','private'),
 ('E3','resolved','B','private'),('E4','draft','B','private');
CREATE SCHEMA published;
CREATE VIEW published.exceptions_v1 AS
 SELECT id AS ticket, status AS current_status, shift
 FROM exceptions WHERE status <> 'draft';
CREATE ROLE reader LOGIN PASSWORD 'test-only';
GRANT USAGE ON SCHEMA published TO reader;
GRANT SELECT ON published.exceptions_v1 TO reader;
