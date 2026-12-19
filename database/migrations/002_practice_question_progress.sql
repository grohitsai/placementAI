CREATE TABLE practice_question_progress (
    question_id CHAR(36) NOT NULL PRIMARY KEY,
    status VARCHAR(20) NOT NULL DEFAULT 'Not Started',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_practice_question_progress_status
        CHECK (status IN ('Not Started', 'In Progress', 'Completed')),
    CONSTRAINT fk_practice_question_progress_question
        FOREIGN KEY (question_id) REFERENCES practice_questions(question_id)
        ON DELETE CASCADE
);

INSERT INTO practice_question_progress (question_id, status)
SELECT
    question.question_id,
    CASE
        WHEN progress.attempt_status IN ('Not Started', 'In Progress', 'Completed')
            THEN progress.attempt_status
        WHEN legacy.is_correct IS NOT NULL
            THEN 'Completed'
        WHEN legacy.submitted_answer IS NOT NULL
            AND legacy.submitted_answer <> ''
            AND legacy.is_correct IS NULL
            THEN 'In Progress'
        ELSE 'Not Started'
    END
FROM practice_questions AS question
LEFT JOIN practice_question_attempts AS progress
    ON progress.attempt_id = (
        SELECT state.attempt_id
        FROM practice_question_attempts AS state
        WHERE state.question_id = question.question_id
        AND state.attempt_status IN ('Not Started', 'In Progress', 'Completed')
        ORDER BY state.attempted_at DESC, state.attempt_id DESC
        LIMIT 1
    )
LEFT JOIN practice_question_attempts AS legacy
    ON legacy.attempt_id = (
        SELECT answer.attempt_id
        FROM practice_question_attempts AS answer
        WHERE answer.question_id = question.question_id
        AND answer.attempt_status = 'Submitted'
        ORDER BY answer.attempted_at DESC, answer.attempt_id DESC
        LIMIT 1
    )
WHERE progress.attempt_id IS NOT NULL OR legacy.attempt_id IS NOT NULL;
