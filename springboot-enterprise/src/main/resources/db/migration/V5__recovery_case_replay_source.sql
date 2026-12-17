ALTER TABLE recovery_case ADD COLUMN source_case_id UUID REFERENCES recovery_case(id);
