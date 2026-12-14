CREATE TABLE work(task TEXT, lane TEXT, minutes INTEGER);
INSERT INTO work VALUES
('search', 'agent', 75),
('resume', 'agent', 60),
('setup', 'agent', 120),
('practice', 'human', 55),
('rehearsal', 'human', 35),
('review', 'human', 15);

-- Exercise 1
SELECT COALESCE(SUM(minutes), 0) AS total_minutes FROM work;

-- Exercise 2
SELECT COALESCE(SUM(minutes), 0) AS agent_minutes FROM work WHERE lane = 'agent';

-- Exercise 3
SELECT COALESCE(SUM(minutes), 0) AS human_minutes FROM work WHERE lane = 'human';
