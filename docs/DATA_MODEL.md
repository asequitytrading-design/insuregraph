# Data Model and Data Dictionary

## Entity relationship overview

```mermaid
erDiagram
  CUSTOMER ||--o{ POLICY : policyholder_for
  CUSTOMER ||--o{ POLICY : insured_on
  PRODUCT ||--o{ POLICY : product_for
  POLICY ||--o{ CLAIM : has
  POLICY ||--|{ BENEFICIARY : designates
  CUSTOMER ||--o{ BENEFICIARY : beneficiary_person
```

A customer may be policyholder, insured, both, or neither. A beneficiary row references both a policy and a customer. In the first Neo4j representation, a Beneficiary node is retained as a designation record and linked to its Customer.

## CSV contracts

### customers.csv
- `customer_id` (string, primary key)
- `first_name`, `last_name` (string)
- `date_of_birth` (ISO date)
- `email`, `phone` (synthetic placeholders)
- `city`, `state`, `country`, `occupation` (string)
- `annual_income` (non-negative integer-like amount in INR)
- `customer_status` (ACTIVE or INACTIVE)
- `consent_marketing` (boolean text true/false)

### products.csv
- `product_id` (string, primary key)
- `product_name`, `product_type`, `description` (string)

### policies.csv
- `policy_id` (string, primary key)
- `policy_status` (ACTIVE, LAPSED, MATURED, CANCELLED)
- `issue_date` (ISO date)
- `face_amount`, `annual_premium` (decimal text, INR)
- `product_id` (foreign key to products)
- `policyholder_customer_id`, `insured_customer_id` (foreign keys to customers)
- `currency` (INR)

### claims.csv
- `claim_id` (string, primary key)
- `policy_id` (foreign key to policies)
- `claim_type` (controlled vocabulary in source data)
- `claim_status` (SUBMITTED, UNDER_REVIEW, APPROVED, REJECTED, PAID)
- `submitted_date` (ISO date)
- `requested_amount`, `paid_amount` (decimal text, INR)
- `currency` (INR)

### beneficiaries.csv
- `beneficiary_id` (string, primary key)
- `policy_id` (foreign key to policies)
- `customer_id` (foreign key to customers)
- `beneficiary_name`, `relationship_to_insured` (string)
- `allocation_pct` (decimal text, 0–100)

## Data semantics

- IDs are strings even when they contain digits.
- Amounts should be parsed using `decimal.Decimal`.
- Dates should be parsed as `datetime.date`.
- Boolean values must be parsed strictly; do not use Python's `bool("false")`.
- Beneficiary allocation is scoped to a policy and should total 100%.
- The sample data is generated for learning, not actuarial realism.
