CREATE TABLE practice_sql_datasets (
    dataset_id CHAR(36) NOT NULL PRIMARY KEY,
    dataset_name VARCHAR(150) NOT NULL,
    description TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE practice_sql_dataset_tables (
    table_id CHAR(36) NOT NULL PRIMARY KEY,
    dataset_id CHAR(36) NOT NULL,
    table_name VARCHAR(64) NOT NULL,
    columns_json TEXT NOT NULL,
    rows_json LONGTEXT NOT NULL,
    display_order INT NOT NULL DEFAULT 0,
    UNIQUE (dataset_id, table_name),
    CONSTRAINT fk_practice_dataset_tables_dataset
        FOREIGN KEY (dataset_id) REFERENCES practice_sql_datasets(dataset_id)
        ON DELETE CASCADE
);

CREATE TABLE practice_questions (
    question_id CHAR(36) NOT NULL PRIMARY KEY,
    category VARCHAR(50) NOT NULL,
    question_kind VARCHAR(20) NOT NULL,
    topic VARCHAR(100) NOT NULL,
    difficulty VARCHAR(20) NULL,
    title VARCHAR(255) NOT NULL,
    prompt LONGTEXT NOT NULL,
    explanation LONGTEXT NULL,
    sql_dataset_id CHAR(36) NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    display_order INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_practice_questions_dataset
        FOREIGN KEY (sql_dataset_id) REFERENCES practice_sql_datasets(dataset_id)
        ON DELETE SET NULL
);

CREATE TABLE practice_question_options (
    option_id CHAR(36) NOT NULL PRIMARY KEY,
    question_id CHAR(36) NOT NULL,
    option_key VARCHAR(16) NOT NULL,
    option_text TEXT NOT NULL,
    is_correct BOOLEAN NOT NULL DEFAULT FALSE,
    display_order INT NOT NULL DEFAULT 0,
    UNIQUE (question_id, option_key),
    CONSTRAINT fk_practice_options_question
        FOREIGN KEY (question_id) REFERENCES practice_questions(question_id)
        ON DELETE CASCADE
);

CREATE TABLE practice_coding_details (
    question_id CHAR(36) NOT NULL PRIMARY KEY,
    input_description LONGTEXT NULL,
    output_description LONGTEXT NULL,
    constraints_text LONGTEXT NULL,
    starter_code LONGTEXT NULL,
    reference_solution LONGTEXT NOT NULL,
    solution_explanation LONGTEXT NOT NULL,
    CONSTRAINT fk_practice_coding_question
        FOREIGN KEY (question_id) REFERENCES practice_questions(question_id)
        ON DELETE CASCADE
);

CREATE TABLE practice_sql_details (
    question_id CHAR(36) NOT NULL PRIMARY KEY,
    reference_query LONGTEXT NOT NULL,
    solution_explanation LONGTEXT NOT NULL,
    CONSTRAINT fk_practice_sql_question
        FOREIGN KEY (question_id) REFERENCES practice_questions(question_id)
        ON DELETE CASCADE
);

CREATE TABLE practice_test_cases (
    test_case_id CHAR(36) NOT NULL PRIMARY KEY,
    question_id CHAR(36) NOT NULL,
    case_kind VARCHAR(20) NOT NULL DEFAULT 'sample',
    input_payload LONGTEXT NULL,
    expected_output LONGTEXT NOT NULL,
    display_order INT NOT NULL DEFAULT 0,
    is_sample BOOLEAN NOT NULL DEFAULT TRUE,
    is_hidden BOOLEAN NOT NULL DEFAULT FALSE,
    CONSTRAINT fk_practice_test_cases_question
        FOREIGN KEY (question_id) REFERENCES practice_questions(question_id)
        ON DELETE CASCADE
);

CREATE TABLE practice_question_attempts (
    attempt_id CHAR(36) NOT NULL PRIMARY KEY,
    session_id INT NOT NULL,
    question_id CHAR(36) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    selected_option_id CHAR(36) NULL,
    submitted_answer LONGTEXT NULL,
    is_correct BOOLEAN NULL,
    score_awarded DECIMAL(5, 2) NULL,
    execution_output LONGTEXT NULL,
    attempt_status VARCHAR(20) NOT NULL DEFAULT 'Submitted',
    attempted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (session_id, question_id, attempt_number),
    CONSTRAINT fk_practice_attempts_session
        FOREIGN KEY (session_id) REFERENCES practice_sessions(session_id)
        ON DELETE CASCADE,
    CONSTRAINT fk_practice_attempts_question
        FOREIGN KEY (question_id) REFERENCES practice_questions(question_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_practice_attempts_option
        FOREIGN KEY (selected_option_id) REFERENCES practice_question_options(option_id)
        ON DELETE SET NULL
);

CREATE INDEX ix_practice_questions_category_topic
    ON practice_questions (category, topic, is_active);
CREATE INDEX ix_practice_attempts_session
    ON practice_question_attempts (session_id, attempted_at);
CREATE INDEX ix_practice_attempts_question
    ON practice_question_attempts (question_id, attempted_at);