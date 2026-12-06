// Creates parent terms even when a parent is absent from the source CSV.
LOAD CSV WITH HEADERS FROM 'file:///taxonomy_terms.csv' AS row
WITH row
WHERE trim(coalesce(row.parent, '')) <> ''
MATCH (child:TaxonomyTerm {name: trim(row.term)})
MERGE (parent:TaxonomyTerm {name: trim(row.parent)})
MERGE (parent)-[:PARENT_OF]->(child);
