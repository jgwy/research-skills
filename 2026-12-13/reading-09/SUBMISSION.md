# Good task — track which paper first supported a conclusion

A researcher reusing a literature graph needs to tell which entities were already linked in the original study and which became comparable after later evidence arrived. A first-paper snapshot that silently includes later aliases or quotations makes this research question hard to answer.

# Good work — queryable views by import stage

Start with the supplied papers, their import order, questions and output contract. Follow SKILL.md to index material, curate short source-specific statements and build the graph. The Python command rebuilds the state at each import from the relevant source records, including only the supported identity decisions. Its update log records additions and ID redirects. Open a saved graph with the query command to check directed relations, source, attribution and experimental condition. Inspect the returned verbatim passage before using a statement in a report. Two papers repeating an idea do not by themselves establish a causal connection.

# Good effect — inspect the same curation in both versions

Two archived scientific curation files were reconstructed using the published and revised commands. The first-source views formerly contained one and three later-paper evidence records, respectively. The revised exports had none. The final graphs retained 66 nodes and 61 edges, and 88 nodes and 89 edges, respectively, including metadata. In both examples a query for a causal edge returned no edges. The revised query explicitly reported that no match was found, where the former reported an answered question because the queried entity existed. These findings test import history and query semantics. Extraction accuracy still depends on the scientific reading of the papers and source-specific curation.

The direct workflow is designed for researchers with an existing predicate set or database schema. Save the actual native output first. A read-only reviewer checks supported JSON graph views for missing endpoints, repeated identities, out-of-period citations and the ordering of quoted clauses. It counts unresolvable sources separately. The richer indexed toolkit remains available for larger corpora and interactive or RDF exports.

In a second exercise, an actual article, an author correction and a later independent report tested revision handling. The first implementation carried the explanation in the notes, with a generic link between the two findings. The revised document-level importer additionally returned a directed correction link with the target DOI and notice passage. Querying the earlier state returned no correction link. If several publications are plausible targets, the user must resolve the ambiguity before transferring the correction.

A separate review with a published correction and a similarly named entity recovered the correct chronology, direction and quantitative scope. The revision used 16 requests in 587 seconds. The previous release needed 32 requests and 850 seconds. An unassisted run also completed correctly in 531 seconds. Each measurement represents one session.
