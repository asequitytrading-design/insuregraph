// Run in Neo4j Browser after copying taxonomy_terms.csv into the active DBMS import directory.
CREATE CONSTRAINT taxonomy_term_name IF NOT EXISTS
FOR (t:TaxonomyTerm) REQUIRE t.name IS UNIQUE;

LOAD CSV WITH HEADERS FROM 'file:///taxonomy_terms.csv' AS row
MERGE (:TaxonomyTerm {name: trim(row.term)});
