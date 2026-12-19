-- Optional DML, SQL Server only. Use after bootstrapping an EMPTY disposable test pair.
SET XACT_ABORT ON;
BEGIN TRANSACTION;
INSERT dbo.hs_parent VALUES (1,N'صنعاء',123.4567,'2026-01-01T00:00:00.0000001');
INSERT dbo.hs_child VALUES (2,1,N'طالب',-1.0001,'2026-02-01T09:01:02.9999999');
COMMIT;
BEGIN TRANSACTION;
UPDATE dbo.hs_child SET amount=1.9900 WHERE id=2;
UPDATE dbo.hs_child SET label=N'باحث' WHERE id=2;
COMMIT;
BEGIN TRANSACTION;
INSERT dbo.hs_parent VALUES (3,N'عدن',1,'2026-01-01T10:00:00.0000012');
UPDATE dbo.hs_child SET parent_id=3 WHERE id=2;
DELETE FROM dbo.hs_parent WHERE id=1;
COMMIT;
BEGIN TRANSACTION;
DELETE FROM dbo.hs_child WHERE id=2;
ROLLBACK;
-- Pause writers and run gate.sql again, then drain and verify.
-- Expected final rows: parent 3, child 2 -> 3 with amount 1.9900.
