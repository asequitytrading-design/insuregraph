// Inspect the hierarchy
MATCH path = (root:TaxonomyTerm)-[:PARENT_OF*0..]->(term:TaxonomyTerm)
WHERE NOT ()-[:PARENT_OF]->(root)
RETURN path;

// List terms whose parent was not itself present as a term in the original CSV.
MATCH (p:TaxonomyTerm)-[:PARENT_OF]->(c:TaxonomyTerm)
RETURN p.name AS parent, collect(c.name) AS children
ORDER BY parent;
