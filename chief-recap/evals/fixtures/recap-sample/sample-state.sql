BEGIN TRANSACTION;
CREATE TABLE events(
  id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(id), kind TEXT NOT NULL, actor TEXT, detail TEXT, created_at TEXT NOT NULL);
CREATE TABLE inbox(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), sender TEXT NOT NULL REFERENCES sessions(id),
  recipient TEXT NOT NULL REFERENCES sessions(id), generation INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('report','answer')), state TEXT, reason TEXT, question TEXT, body TEXT NOT NULL,
  created_at TEXT NOT NULL, acked_at TEXT);
INSERT INTO "inbox" VALUES('m-sample','T-doing','T-doing.g1.lead','main',1,'report','doing',NULL,NULL,'절반 셌어요','2026-12-17T00:00:00Z',NULL);
INSERT INTO "inbox" VALUES('m-ask','T-ask','T-ask.g1.lead','main',1,'report','needs_user',NULL,'테스트 환경만 대상으로 할까요?','범위 확인','2026-12-17T00:00:00Z','2026-12-17T00:00:00Z');
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO "meta" VALUES('schema_version','1');
CREATE TABLE questions(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), generation INTEGER NOT NULL,
  asked_by TEXT NOT NULL REFERENCES sessions(id), msg_id TEXT NOT NULL UNIQUE REFERENCES inbox(id), text TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('open','answered')), answer TEXT, created_at TEXT NOT NULL, answered_at TEXT);
INSERT INTO "questions" VALUES('Q-sample','T-ask',1,'T-ask.g1.lead','m-ask','테스트 환경만 대상으로 할까요?','open',NULL,'2026-12-17T00:00:00Z',NULL);
CREATE TABLE sessions(
  id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(id), role TEXT NOT NULL CHECK(role IN ('main','lead','worker')),
  generation INTEGER NOT NULL, slot INTEGER NOT NULL DEFAULT 0, parent_id TEXT REFERENCES sessions(id),
  host TEXT NOT NULL CHECK(host IN ('herdr','manual','none')),
  status TEXT NOT NULL CHECK(status IN ('allocated','live','failed','stopped')),
  handle TEXT, key_hash TEXT NOT NULL, created_at TEXT NOT NULL,
  report_state TEXT, report_reason TEXT);
INSERT INTO "sessions" VALUES('main',NULL,'main',0,0,NULL,'none','live',NULL,'0000000000000000000000000000000000000000000000000000000000000000','2026-12-17T00:00:00Z',NULL,NULL);
INSERT INTO "sessions" VALUES('T-doing.g1.lead','T-doing','lead',1,0,'main','manual','live','manual','0000000000000000000000000000000000000000000000000000000000000000','2026-12-17T00:00:00Z',NULL,NULL);
INSERT INTO "sessions" VALUES('T-wait.g1.lead','T-wait','lead',1,0,'main','manual','live','manual','0000000000000000000000000000000000000000000000000000000000000000','2026-12-17T00:00:00Z',NULL,NULL);
INSERT INTO "sessions" VALUES('T-ask.g1.lead','T-ask','lead',1,0,'main','manual','live','manual','0000000000000000000000000000000000000000000000000000000000000000','2026-12-17T00:00:00Z','needs_user',NULL);
INSERT INTO "sessions" VALUES('T-done.g1.lead','T-done','lead',1,0,'main','manual','stopped','manual','0000000000000000000000000000000000000000000000000000000000000000','2026-12-17T00:00:00Z',NULL,NULL);
CREATE TABLE tasks(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, level TEXT NOT NULL CHECK(level IN ('high','mid','low')),
  state TEXT NOT NULL CHECK(state IN ('planned','doing','waiting','needs_user','done','held')),
  wait_reason TEXT, generation INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
INSERT INTO "tasks" VALUES('T-doing','샘플 파일 세기','mid','doing',NULL,1,'2026-12-17T00:00:00Z','2026-12-17T00:00:00Z');
INSERT INTO "tasks" VALUES('T-wait','샘플 문서 요약','low','waiting','T-doing 결과를 기다려요',1,'2026-12-17T00:01:00Z','2026-12-17T00:00:00Z');
INSERT INTO "tasks" VALUES('T-ask','샘플 배포 범위 정리','high','needs_user',NULL,1,'2026-12-17T00:02:00Z','2026-12-17T00:00:00Z');
INSERT INTO "tasks" VALUES('T-done','샘플 목록 만들기','low','done',NULL,1,'2026-12-17T00:03:00Z','2026-12-17T00:00:00Z');
CREATE UNIQUE INDEX one_main ON sessions(role) WHERE role='main';
CREATE UNIQUE INDEX one_lead ON sessions(task_id, generation) WHERE role='lead';
CREATE UNIQUE INDEX one_slot ON sessions(task_id, generation, slot) WHERE role='worker';
COMMIT;
