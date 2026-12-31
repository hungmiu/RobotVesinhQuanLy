-- iam.sessions trong từ điển không có cột nhận diện phiên: lưu băm SHA-256 của token (không lưu token thô).
ALTER TABLE iam.sessions ADD COLUMN "token_hash" text NOT NULL;
ALTER TABLE iam.sessions ADD CONSTRAINT uq_sessions_token_hash UNIQUE ("token_hash");
