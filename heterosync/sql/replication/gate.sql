-- Pause writers, wait for in-flight transactions, then run once in a separate session.
-- Keep the tables frozen until bootstrap or the final verification completes.
DECLARE @token varchar(36)=CONVERT(varchar(36),NEWID());
INSERT INTO dbo.hs_gate(token) VALUES (@token);
SELECT @token AS fence;
